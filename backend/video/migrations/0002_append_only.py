# Rates and plans are append-only in the database too: a report of an earlier month must find the value of its day. A
# library's link may change once, to be unlinked (its date and who did it), and is never deleted.

from django.db import migrations

FORWARD = """
CREATE FUNCTION video_refuse_record_change() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION 'this video record is append-only: % on % is refused', TG_OP, TG_TABLE_NAME
        USING ERRCODE = 'insufficient_privilege';
END
$$;
CREATE FUNCTION video_only_unlink() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF OLD.unlinked_at IS NULL AND NEW.unlinked_at IS NOT NULL
        AND (NEW.id, NEW.client_id, NEW.version, NEW.library_uuid, NEW.linked_by_id, NEW.created_at)
            IS NOT DISTINCT FROM
            (OLD.id, OLD.client_id, OLD.version, OLD.library_uuid, OLD.linked_by_id, OLD.created_at)
    THEN
        RETURN NEW;
    END IF;
    RAISE EXCEPTION 'a video library link can only be unlinked, once'
        USING ERRCODE = 'insufficient_privilege';
END
$$;
CREATE TRIGGER video_videolibrary_only_unlink BEFORE UPDATE ON video_videolibrary
    FOR EACH ROW EXECUTE FUNCTION video_only_unlink();
CREATE TRIGGER video_videolibrary_no_delete BEFORE DELETE ON video_videolibrary
    FOR EACH ROW EXECUTE FUNCTION video_refuse_record_change();
CREATE TRIGGER video_videolibrary_no_truncate BEFORE TRUNCATE ON video_videolibrary
    FOR EACH STATEMENT EXECUTE FUNCTION video_refuse_record_change();
CREATE TRIGGER video_videorate_no_change BEFORE UPDATE OR DELETE ON video_videorate
    FOR EACH ROW EXECUTE FUNCTION video_refuse_record_change();
CREATE TRIGGER video_videorate_no_truncate BEFORE TRUNCATE ON video_videorate
    FOR EACH STATEMENT EXECUTE FUNCTION video_refuse_record_change();
CREATE TRIGGER video_videoplan_no_change BEFORE UPDATE OR DELETE ON video_videoplan
    FOR EACH ROW EXECUTE FUNCTION video_refuse_record_change();
CREATE TRIGGER video_videoplan_no_truncate BEFORE TRUNCATE ON video_videoplan
    FOR EACH STATEMENT EXECUTE FUNCTION video_refuse_record_change();
"""

# Unapplying drops the protection and the rows stay; it exists only so a development database can go back.
BACKWARD = """
DROP TRIGGER video_videoplan_no_truncate ON video_videoplan;
DROP TRIGGER video_videoplan_no_change ON video_videoplan;
DROP TRIGGER video_videorate_no_truncate ON video_videorate;
DROP TRIGGER video_videorate_no_change ON video_videorate;
DROP TRIGGER video_videolibrary_no_truncate ON video_videolibrary;
DROP TRIGGER video_videolibrary_no_delete ON video_videolibrary;
DROP TRIGGER video_videolibrary_only_unlink ON video_videolibrary;
DROP FUNCTION video_only_unlink();
DROP FUNCTION video_refuse_record_change();
"""


class Migration(migrations.Migration):
    dependencies = [("video", "0001_initial")]

    operations = [migrations.RunSQL(FORWARD, BACKWARD)]
