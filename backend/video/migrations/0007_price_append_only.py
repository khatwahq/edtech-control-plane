# The selling price list is append-only in the database too, with the function the cost list uses (0002).

from django.db import migrations

FORWARD = """
CREATE TRIGGER video_videoprice_no_change BEFORE UPDATE OR DELETE ON video_videoprice
    FOR EACH ROW EXECUTE FUNCTION video_refuse_record_change();
CREATE TRIGGER video_videoprice_no_truncate BEFORE TRUNCATE ON video_videoprice
    FOR EACH STATEMENT EXECUTE FUNCTION video_refuse_record_change();
"""

BACKWARD = """
DROP TRIGGER video_videoprice_no_truncate ON video_videoprice;
DROP TRIGGER video_videoprice_no_change ON video_videoprice;
"""


class Migration(migrations.Migration):
    dependencies = [("video", "0006_price_list")]

    operations = [migrations.RunSQL(FORWARD, BACKWARD)]
