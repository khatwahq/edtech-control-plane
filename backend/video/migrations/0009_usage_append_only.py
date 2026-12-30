# The readings and the typed GPU minutes are append-only in the database too, with the function of the cost list (0002):
# a month is worked out from them, and a day nobody kept cannot be read again.

from django.db import migrations

FORWARD = """
CREATE TRIGGER video_videousagereading_no_change BEFORE UPDATE OR DELETE ON video_videousagereading
    FOR EACH ROW EXECUTE FUNCTION video_refuse_record_change();
CREATE TRIGGER video_videousagereading_no_truncate BEFORE TRUNCATE ON video_videousagereading
    FOR EACH STATEMENT EXECUTE FUNCTION video_refuse_record_change();
CREATE TRIGGER video_videoextrausage_no_change BEFORE UPDATE OR DELETE ON video_videoextrausage
    FOR EACH ROW EXECUTE FUNCTION video_refuse_record_change();
CREATE TRIGGER video_videoextrausage_no_truncate BEFORE TRUNCATE ON video_videoextrausage
    FOR EACH STATEMENT EXECUTE FUNCTION video_refuse_record_change();
"""

BACKWARD = """
DROP TRIGGER video_videoextrausage_no_truncate ON video_videoextrausage;
DROP TRIGGER video_videoextrausage_no_change ON video_videoextrausage;
DROP TRIGGER video_videousagereading_no_truncate ON video_videousagereading;
DROP TRIGGER video_videousagereading_no_change ON video_videousagereading;
"""


class Migration(migrations.Migration):
    dependencies = [("video", "0008_usage")]

    operations = [migrations.RunSQL(FORWARD, BACKWARD)]
