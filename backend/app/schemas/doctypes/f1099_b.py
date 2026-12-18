from app.models.enums import DocType
from app.schemas.doctypes._base import DocTypeSchema, FieldSpec, money, withholding

# Summary totals only: per-lot detail stays on the page images for the preparer.
SCHEMA = DocTypeSchema(
    doc_type=DocType.FORM_1099_B,
    title="Form 1099-B (summary)",
    fields=(
        FieldSpec("payer_name", "PAYER'S name", "", "text", required=True),
        FieldSpec("payer_tin", "PAYER'S TIN", "", "tin", required=True),
        FieldSpec("recipient_tin", "RECIPIENT'S TIN", "", "tin", required=True),
        FieldSpec("recipient_name", "RECIPIENT'S name", "", "text"),
        FieldSpec("account_number", "Account number", "", "text"),
        money("short_term_proceeds", "1d", "Short-term total proceeds"),
        money("short_term_cost_basis", "1e", "Short-term total cost or other basis"),
        money("short_term_wash_sale", "1g", "Short-term total wash sale loss disallowed"),
        money("short_term_gain_loss", "", "Short-term total gain or (loss)", allow_negative=True),
        money("long_term_proceeds", "1d", "Long-term total proceeds"),
        money("long_term_cost_basis", "1e", "Long-term total cost or other basis"),
        money("long_term_wash_sale", "1g", "Long-term total wash sale loss disallowed"),
        money("long_term_gain_loss", "", "Long-term total gain or (loss)", allow_negative=True),
        money("total_proceeds", "1d", "Total proceeds", required=True),
        money("total_cost_basis", "1e", "Total cost or other basis"),
        withholding("4"),
        money("aggregate_1256_gain_loss", "11", "Aggregate profit or (loss) on contracts",
              allow_negative=True),
    ),
)
