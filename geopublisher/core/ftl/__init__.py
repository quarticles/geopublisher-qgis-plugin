"""GetFeatureInfo (FTL) templates for rasters, from process-data.

ftl_templates.py and ftl_validator.py hold only the definitions of process-data's modules the
plugin uses, each copied line for line (tools/ftl_extract.py, TAKE); ftl_assets/ is copied
unchanged (see SOURCE). Update them with tools/sync_process_data_ftl.sh, never by hand. Left out:
the validator's rendering with GeoServer's engine (FtlValidator: Java or Docker), reading rasters
with gdalinfo and CRs with PyYAML, which a QGIS plugin can't run.
"""
