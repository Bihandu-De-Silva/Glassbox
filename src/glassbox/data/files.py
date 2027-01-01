"""Names of the prepared files, apart from the code that writes them.

`prepare` can open the vault, so model training must not import it, not even for a name.
"""

CUSTOMERS = "customers.parquet"  # The working data, without gender and age
CLEANING = "cleaning.json"
LINEAGE = "lineage.json"
