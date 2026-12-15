from django.conf import settings
from django.db import migrations


INDEX_NAME = "accounts_user_email_ci_uniq"


def validate_environment(apps, schema_editor):
    if settings.AUTH_USER_MODEL != "auth.User":
        raise RuntimeError(
            "This migration requires the standard Django auth.User model."
        )
    if schema_editor.connection.vendor != "postgresql":
        raise RuntimeError(
            "The case-insensitive email index requires PostgreSQL."
        )


def validate_existing_emails(apps, schema_editor):
    with schema_editor.connection.cursor() as cursor:
        cursor.execute(
            "SELECT COUNT(*) FROM auth_user "
            "WHERE email IS NULL OR BTRIM(email) = ''"
        )
        empty_email_count = cursor.fetchone()[0]

        cursor.execute(
            "SELECT COUNT(*) FROM ("
            "  SELECT LOWER(email) FROM auth_user "
            "  GROUP BY LOWER(email) HAVING COUNT(*) > 1"
            ") AS duplicate_emails"
        )
        duplicate_email_groups = cursor.fetchone()[0]

    if empty_email_count:
        raise RuntimeError(
            "Cannot enforce unique user emails: "
            f"{empty_email_count} User row(s) have an empty email. "
            "Review and resolve these records manually before retrying."
        )
    if duplicate_email_groups:
        raise RuntimeError(
            "Cannot enforce case-insensitive unique user emails: "
            f"{duplicate_email_groups} duplicate email group(s) exist. "
            "Review and resolve these records manually before retrying."
        )


class Migration(migrations.Migration):
    atomic = True

    dependencies = [
        ("accounts", "0002_profile_address_profile_date_of_birth_profile_gender"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.RunPython(
            validate_environment,
            reverse_code=migrations.RunPython.noop,
        ),
        migrations.RunSQL(
            sql="LOCK TABLE auth_user IN SHARE ROW EXCLUSIVE MODE",
            reverse_sql=migrations.RunSQL.noop,
        ),
        migrations.RunPython(
            validate_existing_emails,
            reverse_code=migrations.RunPython.noop,
        ),
        migrations.RunSQL(
            sql=(
                f"CREATE UNIQUE INDEX {INDEX_NAME} "
                "ON auth_user (LOWER(email))"
            ),
            reverse_sql=f"DROP INDEX {INDEX_NAME}",
        ),
    ]
