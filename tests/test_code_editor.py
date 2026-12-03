"""The style and template editor: line numbers, and going to the line an error names."""

import unittest

from qgis_env import app

app()

from geopublisher.ui.code_editor import CodeEditor  # noqa: E402


class CodeEditorTest(unittest.TestCase):
    def test_line_numbers_and_error_lines(self):
        editor = CodeEditor("Paste the SLD")
        editor.setPlainText("\n".join(f"<line{i}/>" for i in range(1, 121)))
        editor.resize(400, 300)
        editor.show()
        self.assertGreater(editor.viewportMargins().left(), 0)            # room for the numbers
        two_digits = CodeEditor()
        self.assertGreater(editor.line_numbers_width(), two_digits.line_numbers_width())   # 120 lines: 3 digits
        self.assertTrue(editor.show_error_line("XML syntax error on line 32: unescaped < inside quoted string"))
        self.assertEqual(editor.textCursor().blockNumber(), 31)
        self.assertEqual(editor.textCursor().selectedText(), "<line32/>")
        self.assertEqual(editor.textCursor().positionInBlock(), 0)        # the view stays at the line starts
        self.assertEqual(editor.horizontalScrollBar().value(), 0)
        self.assertTrue(editor.show_error_line("invalid ftl at line 4, column 7: <#if> is never closed"))
        self.assertEqual(editor.textCursor().blockNumber(), 3)
        self.assertFalse(editor.show_error_line("layer already exists"))
        self.assertFalse(editor.go_to_line(500))                          # past the end: stays
        self.assertEqual(editor.textCursor().blockNumber(), 3)
        editor.grab()                                                     # paints the margin without errors
        editor.close()


if __name__ == "__main__":
    unittest.main()
