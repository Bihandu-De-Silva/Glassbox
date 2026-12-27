"""The only door to the protected attributes, gender and age.

They exist to measure fairness and are never model inputs. `features`, `modeling.train` and
`api` must not import this module, directly or through another one. import-linter checks this.
"""
