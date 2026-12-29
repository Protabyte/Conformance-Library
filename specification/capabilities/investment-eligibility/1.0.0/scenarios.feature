# Explains the behavior to people. Nothing here is executed. The tags link to
# requirements, and the tables are compared with fixtures.json and oracle.json.
@capability:synthetic.investment-eligibility @version:1.0.0
Feature: Investment eligibility
  A purchase must fit the budget and pay for itself in time.

  @INV-002 @INV-003 @INV-004
  Scenario Outline: Payback is counted in whole months
    Given a purchase and its expected monthly return
    When the purchase is checked
    Then a partly used month counts as a whole month
    And meeting the maximum exactly is acceptable

    Examples:
      | case    | input.cost_cents | input.monthly_return_cents | input.max_payback_months | output.payback_months | output.eligible |
      | INV-C02 | 120000           | 10000                      | 12                       | 12                    | true            |
      | INV-C03 | 120001           | 10000                      | 12                       | 13                    | false           |

  @INV-003 @INV-005 @INV-006
  Scenario Outline: The budget is a hard limit
    Given a purchase and a budget
    When the purchase is checked
    Then it is acceptable to spend the whole budget
    But one cent more is not

    Examples:
      | case    | input.cost_cents | input.budget_cents | output.eligible | output.reason |
      | INV-C04 | 150000           | 150000             | true            | eligible      |
      | INV-C05 | 150001           | 150000             | false           | over_budget   |

  @INV-002 @INV-004
  Scenario Outline: A purchase that never pays for itself has no payback period
    Given a purchase whose monthly return is zero or negative
    When the purchase is checked
    Then the payback period is null rather than zero

    Examples:
      | case    | input.monthly_return_cents | output.payback_months | output.reason      |
      | INV-C06 | 0                          | null                  | no_positive_return |
      | INV-C07 | -1                         | null                  | no_positive_return |

  @INV-001
  Scenario Outline: Bad input is named, not repaired
    Given an input that breaks its declaration
    When the purchase is checked
    Then the first problem is reported with its field

    Examples:
      | case    | input.budget_cents | error.code       | error.field  |
      | INV-C14 | absent             | missing_field    | budget_cents |
      | INV-C15 | null               | null_not_allowed | budget_cents |
      | INV-C16 | "150000"           | wrong_type       | budget_cents |
