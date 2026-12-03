"""Publishing: the result as soon as the layer is ready, quicker first checks, Stop and the log."""

import itertools
import sys
import unittest
from unittest import mock

from qgis_env import app, close_widget

app()

from qgis.core import QgsProject  # noqa: E402

from fake_graph import FakeGraph  # noqa: E402
from geopublisher.core import publisher, settings  # noqa: E402
from geopublisher.core.client import GraphClient  # noqa: E402
from geopublisher.core.publish_log import LOG_TAB, PublishLog, duration  # noqa: E402
from geopublisher.core.publisher import PublishJob, PublishTask  # noqa: E402
from test_publish import make_vector_layer  # noqa: E402

WAITING = {"ready": False, "conditions": [{"type": "Ready", "status": "False", "message":
           "Missing dependency: Layer 'parks' in workspace 'geopublisher'. Publish FeatureType or Coverage first."}]}


class HelpersTest(unittest.TestCase):
    def test_checks_start_soon(self):
        self.assertEqual(list(itertools.islice(publisher._waits(5), 6)), [1, 2, 4, 5, 5, 5])
        self.assertEqual(list(itertools.islice(publisher._waits(10), 5)), [1, 2, 4, 10, 10])
        self.assertEqual(list(itertools.islice(publisher._waits(0), 3)), [0, 0, 0])   # tests

    def test_durations(self):
        self.assertEqual([duration(s) for s in (0.42, 12.4, 125, 3725)], ["0.4 s", "12 s", "2 min 05 s", "1 h 02 min"])

    def test_log_is_redacted_and_in_qgis_log_panel(self):
        from geopublisher.core import publish_log
        with mock.patch.object(publish_log.QgsMessageLog, "logMessage") as qgis_log:
            log = PublishLog("Publishing x")
            log.add("GET https://acct.blob.core.windows.net/c/a.tif?sv=2024&sig=SECRETSIG → 200", "warning")
        self.assertNotIn("SECRETSIG", log.text())
        message, tab, level = qgis_log.call_args[0][:3]
        self.assertEqual((message, tab), (log.lines()[-1], LOG_TAB))        # QGIS's Log Messages, our tab
        self.assertNotIn("SECRETSIG", message)


class TaskTest(unittest.TestCase):
    def setUp(self):
        publisher.POLL_INTERVAL_S = publisher.READY_INTERVAL_S = 0
        self.graph = FakeGraph()
        self.addCleanup(self.graph.close)
        self.client = GraphClient(self.graph.url, "analyst1", "secret")
        self.client.sign_in()

    def _task(self, job, wms_authcfg=""):
        from geopublisher.core import wms
        task = PublishTask(self.client, job, [wms.MapLogin(authcfg=wms_authcfg)] if wms_authcfg else None)
        events = []
        task.step_changed.connect(lambda s, state, d: events.append((s, state, d)))
        task.published.connect(lambda ready: events.append(("published", ready)))
        return task, events

    def test_result_before_the_map_check(self):
        self.graph.wms_layers = []                                    # never on the map in this test
        authcfg = settings.save_wms_token(self.graph.url, "WMS-TOKEN")
        task, events = self._task(PublishJob.from_layer(make_vector_layer(False), "parks", "Parks", []), authcfg)
        with mock.patch.object(publisher, "MAP_ATTEMPTS", 2):
            self.assertTrue(task.run(), task.error)
        published = events.index(("published", True))
        self.assertLess(published, events.index(("map", "running", "")))       # shown before the map wait
        self.assertEqual(events[-1][:2], ("map", "warning"))

    def test_log_has_steps_requests_and_no_token(self):
        self.graph.api_tokens = {"01JSECRETTOKEN": {"rights": {"WRITE_PUBLISHING"}}}
        client = GraphClient.with_api_token(self.graph.url, "01JSECRETTOKEN")
        client.sign_in()
        task = PublishTask(client, PublishJob.from_layer(make_vector_layer(False), "parks", "Parks", []))
        self.assertTrue(task.run(), task.error)
        text = task.log.text()
        for expected in ("Prepare data done in", "POST /geopublisher/vector → 202", "Publishing done in",
                         "Layer ready done in", "Published in"):
            self.assertIn(expected, text)
        self.assertNotIn("01JSECRETTOKEN", text)

    def test_graph_says_why_the_layer_waits(self):
        self.graph.status_steps["parks"] = [WAITING, WAITING, {"ready": True}]
        task, events = self._task(PublishJob.from_layer(make_vector_layer(False), "parks", "Parks", []))
        self.assertTrue(task.run(), task.error)
        self.assertIn(("ready", "running", "The server is still setting it up (details in the log)"), events)
        self.assertIn("The server says the layer is waiting: Missing dependency", task.log.text())
        self.assertEqual(sum(1 for e in events if e[2:] == ("The server is still setting it up (details in the log)",)), 1)

    def test_stop_before_graph_has_the_layer(self):
        task, _ = self._task(PublishJob.from_layer(make_vector_layer(False), "parks", "Parks", []))
        real = self.client.create_unique_style

        def style_then_stop(*args, **kwargs):
            name = real(*args, **kwargs)
            task.cancel()                                            # Stop while the style is sent
            return name
        with mock.patch.object(self.client, "create_unique_style", style_then_stop):
            self.assertFalse(task.run())
        self.assertTrue(task.stopped)
        self.assertTrue(task.error.startswith("Stopped. Nothing was published"), task.error)
        self.assertIn("is reused next time", task.error)                 # the style it had created
        self.assertNotIn("parks", self.graph.layers)

    def test_stop_after_graph_has_the_layer(self):
        self.graph.import_steps = ["Importing"] * 50
        real = self.client.vector_status

        def status(import_id):
            task.cancel()                                            # Stop while Graph imports
            return real(import_id)
        task, events = self._task(PublishJob.from_layer(make_vector_layer(False), "parks", "Parks", []))
        with mock.patch.object(self.client, "vector_status", status):
            self.assertTrue(task.run(), task.error)                  # nothing failed: Graph carries on
        self.assertIn("The server carries on publishing the layer", task.error)
        self.assertIn(("published", False), events)                  # shown as published, not ready
        self.assertEqual(events[-2][:2], ("import", "warning"))
        self.assertNotIn(("import", "failed"), [e[:2] for e in events])
        self.assertIn("Stopped waiting after", task.log.text())

    def test_graph_refusing_the_layer_while_stopping_is_a_failure(self):
        """Graph said Failed: that's the outcome, also when Stop was clicked meanwhile."""
        self.graph.import_steps = ["Importing", "Failed"]
        task, _ = self._task(PublishJob.from_layer(make_vector_layer(False), "parks", "Parks", []))
        real = self.client.vector_status

        def status(import_id):
            answer = real(import_id)
            if answer["status"] == "Failed":
                task.stopped = True                                  # Stop clicked as Graph answered
            return answer
        with mock.patch.object(self.client, "vector_status", status):
            self.assertFalse(task.run())
        self.assertIn("The server could not import the layer", task.error)

    def test_icon_upload_stops_with_stop(self):
        """The icon upload is told about Stop as the other steps are (isCanceled() alone misses a
        Stop clicked before QGIS started the task)."""
        from geopublisher.core import icons
        task, _ = self._task(PublishJob.from_layer(make_vector_layer(False), "parks", "Parks", []))
        task.job.style_icons = icons.StyleIcons()
        task.stopped = True
        with mock.patch.object(icons, "upload", return_value=("<sld/>", [])) as upload:
            task._with_icons("<sld/>")
        self.assertTrue(upload.call_args[0][3]())


    def test_stop_after_graph_got_the_upload_and_has_the_layer(self):
        """Stop cut off Graph's answer, but Graph took the upload: the task asks Graph and says so."""
        from geopublisher.core.client import GraphError
        task, _ = self._task(PublishJob.from_layer(make_vector_layer(False), "parks", "Parks", []))
        real = self.client.publish_vector

        def upload_then_stop(*args, **kwargs):
            real(*args, **kwargs)                                    # Graph has it...
            self.graph.layers["parks"] = "vector"                    # ...and lists it
            task.cancel()
            raise GraphError("Operation canceled")                   # ...but its answer was cut off
        with mock.patch.object(self.client, "publish_vector", upload_then_stop):
            self.assertTrue(task.run(), task.error)                  # Graph has it: not a failure
        self.assertTrue(task.sent)                                   # the whole body went out
        self.assertTrue(task.accepted)                               # Graph lists the layer
        self.assertTrue(task.may_have_published)
        self.assertIn("The server carries on publishing the layer", task.error)
        self.assertNotIn("Nothing was published", task.error)

    def test_stop_after_the_upload_before_graph_lists_it(self):
        from geopublisher.core import http
        from geopublisher.core.client import GraphError
        task, _ = self._task(PublishJob.from_layer(make_vector_layer(False), "parks", "Parks", []))

        def sent_then_stop(*args, **kwargs):
            http.current_on_sent()(self.graph.url + "/geopublisher/vector")   # the body went out
            task.cancel()
            raise GraphError("Operation canceled")
        with mock.patch.object(self.client, "publish_vector", sent_then_stop):
            self.assertFalse(task.run())
        self.assertFalse(task.accepted)
        self.assertTrue(task.may_have_published)
        self.assertIn("The server may still publish it", task.error)
        self.assertNotIn("is reused next time", task.error)

    def _sent_then(self, error):
        from geopublisher.core import http
        task, _ = self._task(PublishJob.from_layer(make_vector_layer(False), "parks", "Parks", []))

        def sent_then_error(*args, **kwargs):
            http.current_on_sent()(self.graph.url + "/geopublisher/vector")   # the body went out
            raise error
        with mock.patch.object(self.client, "publish_vector", sent_then_error):
            self.assertFalse(task.run())
        return task

    def test_a_gateway_error_after_the_upload_is_not_the_servers_answer(self):
        """A proxy's 502/503/504 once the whole layer went out: the server may have it all the same."""
        from geopublisher.core.client import GraphError
        for status in (502, 503, 504):
            with self.subTest(status=status):
                task = self._sent_then(GraphError("Gateway Timeout", status))
                self.assertTrue(task.may_have_published)
                self.assertIn("Gateway Timeout", task.error)
                self.assertIn("The server may still publish it", task.error)

    def test_the_servers_refusal_after_the_upload_published_nothing(self):
        from geopublisher.core.client import GraphError
        task = self._sent_then(GraphError("A layer with this name already exists: parks", 409))
        self.assertFalse(task.may_have_published)
        self.assertNotIn("may still publish", task.error)

    def test_a_sign_in_on_the_way_is_not_the_upload(self):
        task, _ = self._task(PublishJob.from_layer(make_vector_layer(False), "parks", "Parks", []))
        task._mark_sent(self.graph.url + "/graph/api/v1/login")
        self.assertFalse(task.sent)



class PageTest(unittest.TestCase):
    def setUp(self):
        from geopublisher.ui import session as session_module
        from geopublisher.ui.publish_tab import PublishTab
        publisher.POLL_INTERVAL_S = publisher.READY_INTERVAL_S = 0
        self.graph = FakeGraph()
        self.addCleanup(self.graph.close)
        session_module.SESSION = None
        session_module.session().sign_in(self.graph.url, "analyst1", "secret", remember=False)
        self.layer = make_vector_layer(False)
        QgsProject.instance().addMapLayer(self.layer)
        self.addCleanup(QgsProject.instance().removeAllMapLayers)
        self.tab = PublishTab(mock.MagicMock())
        self.addCleanup(close_widget, self.tab)
        self.tab.select_layer(self.layer)
        self.tab.name.setText("parks")

    def _publish(self):
        with mock.patch.object(type(self.tab), "_confirm", return_value=True), \
                mock.patch("geopublisher.ui.publish_tab.QgsApplication.taskManager"):
            self.tab._publish()

    def test_progress_then_result(self):
        self._publish()
        tab = self.tab
        self.assertFalse(tab.stop_button.isHidden())
        self.assertTrue(tab.again_button.isHidden())
        self.assertTrue(tab.task.run(), tab.task.error)              # runs here; signals arrive directly
        self.assertTrue(tab.progress_bar.isHidden())                 # the result, not a full bar
        self.assertIn("Published in", tab.progress_step.text())
        self.assertFalse(tab.add_to_map_button.isHidden())
        self.assertIn("Prepare data — ", tab.progress_steps.text())
        self.assertRegex(tab.progress_steps.text(), r"Layer ready · \d")      # with its time
        self.assertNotRegex(tab.progress_steps.text(), r"no WMS token saved · ")  # a skipped step has none
        tab._on_finished(True)
        self.assertFalse(tab.add_to_map_button.isHidden())           # still there after the map check
        self.assertFalse(tab.view_status_button.isHidden())
        self.assertTrue(tab.stop_button.isHidden())

    def test_log_section_and_copy(self):
        from qgis.PyQt.QtGui import QGuiApplication
        self._publish()
        self.tab.task.run()
        self.tab._on_finished(True)
        self.assertTrue(self.tab.log_view.isHidden())
        self.tab.log_toggle.click()
        self.assertIn("Layer ready done in", self.tab.log_view.toPlainText())
        self.tab.log_copy.click()
        self.assertEqual(QGuiApplication.clipboard().text(), self.tab._log.text())

    def test_failure_report_has_the_log(self):
        self.graph.import_steps = ["Importing", "Failed"]
        self._publish()
        self.assertFalse(self.tab.task.run())
        self.tab._on_finished(False)
        _subject, body = self.tab._failure_report()
        self.assertIn("— publish log —", body)
        self.assertIn("Publishing failed in", body)

    def test_style_of_a_layer_graph_may_have_is_not_reused(self):
        """Stopped after Graph took the layer: the style it uses isn't offered to the next publish."""
        self.graph.import_steps = ["Importing"] * 50
        self._publish()
        task = self.tab.task
        real = task.client.vector_status

        def status(import_id):
            task.stopped = True                                      # Stop while Graph imports (the task
            task._feedback.cancel()                                  # runs here, not in QGIS's manager)
            return real(import_id)
        with mock.patch.object(task.client, "vector_status", status), \
                mock.patch.object(settings, "remember_title") as remember:
            self.assertTrue(task.run(), task.error)
            self.assertTrue(task.style_created)
            self.tab._on_finished(True)
        self.assertEqual(self.tab._spare_styles, {})
        self.assertNotIn("publishing again uses it", self.tab.progress_error.text())
        remember.assert_called_once()                                # the Layers tab shows its title
        self.assertEqual(self.tab.progress_title.text(), "Stopped waiting for parks")
        self.assertIn("The server carries on publishing the layer", self.tab.progress_step.text())
        self.assertTrue(self.tab.report_button.isHidden())          # not a failure: nothing to report
        self.assertFalse(self.tab.view_status_button.isHidden())

    def test_stop_before_graph_has_the_layer_is_not_a_failure(self):
        self._publish()
        with mock.patch.object(settings, "remember_title") as remember:
            self.tab._stop()                                         # ends through taskTerminated
        self.assertIsNone(self.tab.task)
        remember.assert_not_called()
        self.assertEqual(self.tab.progress_title.text(), "Stopped publishing parks")
        self.assertIn("Nothing was published", self.tab.progress_error.text())
        self.assertTrue(self.tab.report_button.isHidden())
        self.assertTrue(self.tab.copy_button.isHidden())

    def test_stopped_while_hidden_is_a_warning_not_a_failure(self):
        from qgis.core import Qgis
        self._publish()
        bar = self.tab.iface.messageBar()
        with mock.patch.object(type(self.tab), "isVisible", return_value=False):
            self.tab._stop()
        bar.pushWidget.assert_not_called()                           # no Critical "Could not publish" with Report
        text, level = bar.pushMessage.call_args[0][1], bar.pushMessage.call_args[0][2]
        self.assertIn("Stopped publishing parks", text)
        self.assertEqual(level, Qgis.MessageLevel.Warning)

    def test_add_to_map_in_the_notice_adds_the_layer_it_names(self):
        """The message bar's Add to map, clicked after the next publish started, still adds the
        layer the notice is about, under that layer's title."""
        self.tab.title.setText("City parks")
        self._publish()
        first = self.tab.task
        first.accepted = first.ready = True
        bar = self.tab.iface.messageBar()
        with mock.patch.object(type(self.tab), "isVisible", return_value=False), \
                mock.patch.object(settings, "remember_title"):
            first.taskCompleted.emit()                                # published while the dock was hidden
        button = bar.createMessage.return_value.layout.return_value.addWidget.call_args[0][0]
        self.tab.again_button.click()
        self.tab.name.setText("lakes")
        self.tab.title.setText("Lakes")
        self._publish()                                               # the next publish is under way
        with mock.patch("geopublisher.ui.publish_tab.add_to_map") as add:
            button.click()
        add.assert_called_once_with(mock.ANY, "parks", "City parks")

    def _published_then_another(self):
        """A publish that's Ready while its map check runs on; the user clicks Publish another."""
        self._publish()
        first = self.tab.task
        first.accepted = first.ready = True                           # Graph has it and it's Ready
        first.published.emit(True)                                    # the result shows now
        self.assertFalse(self.tab.again_button.isHidden())
        self.tab.again_button.click()
        return first

    def test_publish_another_while_the_map_check_runs(self):
        first = self._published_then_another()
        self.assertIsNone(self.tab.task)
        self.assertEqual(self.tab.stack.currentIndex(), 0)
        with mock.patch.object(settings, "remember_title") as remember:
            first.step_changed.emit("map", "done", "GRAPHVECTOR:parks")
            first.taskCompleted.emit()                                # the old map check ends
        self.assertEqual(self.tab.stack.currentIndex(), 0)            # the form stays
        self.assertTrue(self.tab.publish_button.isVisible() or not self.tab.isVisible())
        remember.assert_called_once_with(self.graph.url, "parks", first.job.title)
        self.assertEqual(self.tab._background, set())

    def test_an_earlier_publish_ending_lists_the_style_it_made(self):
        """The style an earlier publish made is in the Style list once it ends, as when it ends on
        screen: the next publish can choose it."""
        from geopublisher.ui import session as session_module
        first = self._published_then_another()
        first.style_created = True
        with mock.patch.object(session_module.session(), "refresh_styles") as refresh:
            first.taskCompleted.emit()
        refresh.assert_called_once()

    def test_an_earlier_publish_ending_leaves_the_next_one_alone(self):
        first = self._published_then_another()
        self.tab.name.setText("parks2")
        self._publish()
        second = self.tab.task
        self.assertIsNot(second, first)
        steps = dict(self.tab._steps)
        first.step_changed.emit("map", "done", "GRAPHVECTOR:parks")   # the old task's last steps
        first.progressChanged.emit(100)
        first.taskCompleted.emit()
        self.assertIs(self.tab.task, second)                          # not taken over
        self.assertEqual(self.tab._steps, steps)
        self.assertFalse(self.tab.stop_button.isHidden())             # still the running page
        self.assertNotEqual(self.tab.progress_bar.value(), 100)
        self.assertTrue(second.run(), second.error)
        second.taskCompleted.emit()                                   # ends normally, no AttributeError
        self.assertIsNone(self.tab.task)
        self.assertEqual(self.tab.progress_title.text(), "Published parks2")

    def _slot_errors(self):
        """Exceptions raised in slots called by a signal (PyQt reports them through excepthook)."""
        errors = []
        old = sys.excepthook
        sys.excepthook = lambda *exc: errors.append(exc[1])
        self.addCleanup(setattr, sys, "excepthook", old)
        return errors

    def test_a_publish_ending_after_sign_out(self):
        """Signed out while the map check runs: the tab is detached and deleted (as the dock does),
        and when the task ends its title is still kept for the server it published to."""
        from geopublisher.ui import session as session_module
        self._publish()
        task = self.tab.task
        task.accepted = task.ready = True
        task.published.emit(True)
        close_widget(self.tab)                                        # what the dock does on sign-out
        session_module.session().sign_out()
        errors = self._slot_errors()
        with mock.patch.object(settings, "remember_title") as remember:
            task.step_changed.emit("map", "done", "GRAPHVECTOR:parks")
            task.taskCompleted.emit()
        self.assertEqual(errors, [])
        remember.assert_called_once_with(self.graph.url, "parks", task.job.title)

    def test_a_publish_ending_after_switching_server(self):
        """Another server signed in meanwhile: the title goes to the server published to, and the
        new server's layer list isn't refreshed for it."""
        from geopublisher.ui import session as session_module
        self._publish()
        task = self.tab.task
        task.accepted = task.ready = True
        task.published.emit(True)
        other = FakeGraph()
        self.addCleanup(other.close)
        session_module.session().sign_out()
        session_module.session().sign_in(other.url, "analyst1", "secret", remember=False)
        errors = self._slot_errors()
        with mock.patch.object(settings, "remember_title") as remember, \
                mock.patch.object(session_module.session(), "refresh_layers") as refresh:
            task.taskCompleted.emit()
        self.assertEqual(errors, [])
        remember.assert_called_once_with(self.graph.url, "parks", task.job.title)
        refresh.assert_not_called()

    def test_stop_before_the_task_starts(self):
        """QGIS ends a task that hasn't started yet at once (it never runs): the page still says
        it was stopped, and why."""
        self._publish()
        self.tab._stop()
        self.assertIsNone(self.tab.task)                              # finished through taskTerminated
        self.assertTrue(self.tab.progress_title.text().startswith("Stopped publishing"))
        self.assertIn("Nothing was published", self.tab.progress_error.text())


if __name__ == "__main__":
    unittest.main()
