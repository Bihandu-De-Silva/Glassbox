"""Names of the raw columns: spec section 5.1.

UCI's CSV file calls them `X1` to `X23` and `Y`. Everything after reading uses the names of the
original workbook, which say what a column means.
"""

ID = "ID"
LABEL = "default payment next month"

# Needed to measure fairness and nothing else. They live in the vault only.
PROTECTED = ("SEX", "AGE")

# From September back to April 2005. The source has no `PAY_1`.
STATUS = ("PAY_0", "PAY_2", "PAY_3", "PAY_4", "PAY_5", "PAY_6")
BILLS = tuple(f"BILL_AMT{month}" for month in range(1, 7))
PAYMENTS = tuple(f"PAY_AMT{month}" for month in range(1, 7))

_ATTRIBUTES = ("LIMIT_BAL", "SEX", "EDUCATION", "MARRIAGE", "AGE", *STATUS, *BILLS, *PAYMENTS)

# From the name in the file to the name used here, in the order of the file
NAMES = {ID: ID, **{f"X{n}": name for n, name in enumerate(_ATTRIBUTES, start=1)}, "Y": LABEL}
