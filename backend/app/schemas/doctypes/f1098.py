from app.models.enums import DocType
from app.schemas.doctypes._base import DocTypeSchema, FieldSpec, money

# On Form 1098 the lender is the "RECIPIENT" and our client is the "PAYER/BORROWER";
# our shared keys follow issuer/client roles, not the IRS words.
SCHEMA = DocTypeSchema(
    doc_type=DocType.FORM_1098,
    title="Form 1098",
    fields=(
        FieldSpec("payer_name", "RECIPIENT'S/LENDER'S name", "", "text", required=True),
        FieldSpec("payer_tin", "RECIPIENT'S/LENDER'S TIN", "", "tin", required=True),
        FieldSpec("recipient_tin", "PAYER'S/BORROWER'S TIN", "", "tin", required=True),
        FieldSpec("recipient_name", "PAYER'S/BORROWER'S name", "", "text"),
        money("mortgage_interest", "1", "Mortgage interest received from payer(s)/borrower(s)",
              required=True),
        money("outstanding_principal", "2", "Outstanding mortgage principal"),
        FieldSpec("origination_date", "Mortgage origination date", "3", "date"),
        money("refund_overpaid_interest", "4", "Refund of overpaid interest"),
        money("mortgage_insurance_premiums", "5", "Mortgage insurance premiums"),
        money("points_paid", "6", "Points paid on purchase of principal residence"),
        FieldSpec("property_address", "Address or description of property securing mortgage",
                  "8", "text"),
        FieldSpec("number_of_properties", "Number of properties securing the mortgage", "9",
                  "text"),
        money("other", "10", "Other"),
        FieldSpec("acquisition_date", "Mortgage acquisition date", "11", "date"),
    ),
)
