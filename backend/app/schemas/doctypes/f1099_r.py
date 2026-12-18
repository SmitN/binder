from app.models.enums import DocType
from app.schemas.doctypes._base import DocTypeSchema, FieldSpec, money, withholding

SCHEMA = DocTypeSchema(
    doc_type=DocType.FORM_1099_R,
    title="Form 1099-R",
    fields=(
        FieldSpec("payer_name", "PAYER'S name", "", "text", required=True),
        FieldSpec("payer_tin", "PAYER'S TIN", "", "tin", required=True),
        FieldSpec("recipient_tin", "RECIPIENT'S TIN", "", "tin", required=True),
        FieldSpec("recipient_name", "RECIPIENT'S name", "", "text"),
        money("gross_distribution", "1", "Gross distribution", required=True),
        money("taxable_amount", "2a", "Taxable amount"),
        FieldSpec("taxable_not_determined", "Taxable amount not determined", "2b", "bool"),
        FieldSpec("total_distribution", "Total distribution", "2b", "bool"),
        money("capital_gain", "3", "Capital gain (included in box 2a)"),
        withholding("4"),
        money("employee_contributions", "5",
              "Employee contributions/Designated Roth contributions or insurance premiums"),
        money("net_unrealized_appreciation", "6",
              "Net unrealized appreciation in employer's securities"),
        FieldSpec("distribution_code", "Distribution code(s)", "7", "code", required=True),
        FieldSpec("ira_sep_simple", "IRA/SEP/SIMPLE", "7", "bool"),
        FieldSpec("total_distribution_percent", "Your percentage of total distribution", "9a",
                  "percent"),
        money("state_tax_withheld", "14", "State tax withheld"),
        FieldSpec("state", "State/Payer's state no.", "15", "text"),
        money("state_distribution", "16", "State distribution"),
    ),
)
