# The prepaid providers' wallets (owner, 25 Dec): one new append-only table, with the refusal of migration 0005. An entry
# is never changed, deleted or truncated, whatever the client; no existing row is read or written.

import django.db.models.deletion
import uuid
from django.conf import settings
from django.db import migrations, models


FORWARD = """
CREATE TRIGGER aireviewer_aiwalletentry_no_change BEFORE UPDATE OR DELETE ON aireviewer_aiwalletentry
    FOR EACH ROW EXECUTE FUNCTION aireviewer_refuse_record_change();
CREATE TRIGGER aireviewer_aiwalletentry_no_truncate BEFORE TRUNCATE ON aireviewer_aiwalletentry
    FOR EACH STATEMENT EXECUTE FUNCTION aireviewer_refuse_record_change();
"""
BACKWARD = """
DROP TRIGGER aireviewer_aiwalletentry_no_truncate ON aireviewer_aiwalletentry;
DROP TRIGGER aireviewer_aiwalletentry_no_change ON aireviewer_aiwalletentry;
"""


class Migration(migrations.Migration):

    dependencies = [
        ('aireviewer', '0006_plan_and_pack_defaults'),
        ('expenses', '0010_expense_number'),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name='AiWalletEntry',
            fields=[
                ('id', models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ('created_at', models.DateTimeField(auto_now_add=True)),
                ('updated_at', models.DateTimeField(auto_now=True)),
                ('provider', models.CharField(choices=[('azure_speech', 'Azure Speech'), ('anthropic', 'Anthropic'), ('deepseek', 'Deepseek')], max_length=12)),
                ('version', models.PositiveIntegerField()),
                ('kind', models.CharField(choices=[('topup', 'Topup'), ('reconcile', 'Reconcile'), ('reset', 'Reset')], max_length=9)),
                ('credit_micro', models.PositiveBigIntegerField(blank=True, null=True)),
                ('paid_on', models.DateField(blank=True, null=True)),
                ('in_balance', models.BooleanField(default=False)),
                ('balance_micro', models.PositiveBigIntegerField(blank=True, null=True)),
                ('expected_micro', models.BigIntegerField(blank=True, null=True)),
                ('total_micro', models.PositiveBigIntegerField(blank=True, null=True)),
                ('read_at', models.DateTimeField(blank=True, null=True)),
                ('created_by', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name='+', to=settings.AUTH_USER_MODEL)),
                ('expense', models.OneToOneField(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name='ai_topup', to='expenses.expense')),
            ],
            options={
                'ordering': ['provider', 'version'],
                'constraints': [models.UniqueConstraint(fields=('provider', 'version'), name='aireviewer_wallet_version_once'), models.CheckConstraint(condition=models.Q(('provider__in', ('anthropic', 'deepseek'))), name='aireviewer_wallet_provider_prepaid'), models.CheckConstraint(condition=models.Q(('version__gte', 1)), name='aireviewer_wallet_version_from_one'), models.CheckConstraint(condition=models.Q(models.Q(('balance_micro__isnull', True), ('created_by__isnull', False), ('credit_micro__gt', 0), ('expected_micro__isnull', True), ('expense__isnull', False), ('kind', 'topup'), ('paid_on__isnull', False), ('read_at__isnull', True), ('total_micro__isnull', True)), models.Q(('balance_micro__isnull', False), ('created_by__isnull', False), ('credit_micro__isnull', True), ('expense__isnull', True), ('in_balance', False), ('kind', 'reconcile'), ('paid_on__isnull', True), ('read_at__isnull', False), ('total_micro__isnull', False)), models.Q(('balance_micro__isnull', True), ('created_by__isnull', True), ('credit_micro__isnull', True), ('expected_micro__isnull', True), ('expense__isnull', True), ('in_balance', False), ('kind', 'reset'), ('paid_on__isnull', True), ('read_at__isnull', False), ('total_micro__isnull', False)), _connector='OR'), name='aireviewer_wallet_shape')],
            },
        ),
        migrations.RunSQL(FORWARD, BACKWARD),
    ]
