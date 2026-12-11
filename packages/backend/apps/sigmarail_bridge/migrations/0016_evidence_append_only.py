"""Postgres refuses UPDATE and DELETE on the evidence tables, and the workspace and user a record
names are PROTECT (#935, ADR 0036 rule 2, ADR 0037 rule 1).

The models' save and delete guards don't cover a bulk ``update()``, straight SQL or a cascade.
"""

import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models

TABLES = ("sigmarail_bridge_risksignoff", "sigmarail_bridge_validatordecision", "sigmarail_bridge_validatoroverride")

FUNCTION = """
CREATE FUNCTION sigmarail_evidence_append_only() RETURNS trigger AS $$
BEGIN
    RAISE EXCEPTION '% on %: evidence is append-only; record a new row instead (ADR 0036 rule 2)',
        TG_OP, TG_TABLE_NAME;
END;
$$ LANGUAGE plpgsql;
"""


def _protect(model_name, related_name, to, null):
    return migrations.AlterField(
        model_name=model_name, name="user" if to == settings.AUTH_USER_MODEL else "tenant",
        field=models.ForeignKey(null=null, blank=null, on_delete=django.db.models.deletion.PROTECT,
                                related_name=related_name, to=to))


class Migration(migrations.Migration):
    dependencies = [
        ("sigmarail_bridge", "0015_evidence_store"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        *(_protect(model, related, to, null)
          for model, related in (("risksignoff", "sigmarail_risk_sign_offs"),
                                 ("validatordecision", "sigmarail_validator_decisions"),
                                 ("validatoroverride", "sigmarail_validator_overrides"))
          for to, null in (("multitenancy.tenant", False), (settings.AUTH_USER_MODEL, True))),
        migrations.RunSQL(
            [FUNCTION] + [f"CREATE TRIGGER {table}_append_only BEFORE UPDATE OR DELETE ON {table} "
                          "FOR EACH ROW EXECUTE FUNCTION sigmarail_evidence_append_only();" for table in TABLES],
            [f"DROP TRIGGER IF EXISTS {table}_append_only ON {table};" for table in TABLES]
            + ["DROP FUNCTION IF EXISTS sigmarail_evidence_append_only();"],
        ),
    ]
