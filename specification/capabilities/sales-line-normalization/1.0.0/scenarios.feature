# Explains the behavior to people. Nothing here is executed. The tags link to
# requirements, and the tables are compared with fixtures.json and oracle.json.
@capability:synthetic.sales-line-normalization @version:1.0.0
Feature: Sales line normalization
  An unknown quantity must never look like a quantity of zero.

  @LINE-002 @LINE-003 @LINE-005 @LINE-007
  Scenario Outline: Absent, null and zero are three different facts
    Given a sales line with a unit price of 500 cents
    When the line is normalized
    Then only a known quantity produces an amount

    Examples:
      | case     | input.units | output.units_status | output.gross_cents | output.net_cents |
      | LINE-C01 | absent      | not_supplied        | null               | null             |
      | LINE-C02 | null        | withheld            | null               | null             |
      | LINE-C03 | 0           | zero                | 0                  | 0                |
      | LINE-C04 | 3           | counted             | 1500               | 1500             |

  @LINE-004
  Scenario Outline: A discount cannot be larger than the line
    Given a sales line of 3 units at 500 cents
    When the line is normalized
    Then a discount of the whole amount is acceptable
    But one cent more is rejected

    Examples:
      | case     | input.discount_cents | output.net_cents | error.code             |
      | LINE-C06 | 1500                 | 0                |                        |
      | LINE-C07 | 1501                 |                  | discount_exceeds_gross |

  @LINE-006
  Scenario Outline: Amounts that are too large are rejected
    Given a sales line with a very large quantity
    When the line is normalized
    Then the largest allowed amount is kept exactly
    And anything larger is rejected rather than wrapped or clamped

    Examples:
      | case     | input.units      | input.unit_price_cents | output.gross_cents | error.code       |
      | LINE-C13 | 9007199254740991 | 1                      | 9007199254740991   |                  |
      | LINE-C14 | 4503599627370496 | 2                      |                    | numeric_overflow |
      | LINE-C15 | 9007199254740991 | 9007199254740991       |                    | numeric_overflow |

  @LINE-001
  Scenario Outline: Quantities are not converted
    Given a sales line whose quantity is not a whole number
    When the line is normalized
    Then the quantity is refused

    Examples:
      | case     | input.units | error.code | error.field |
      | LINE-C23 | "3"         | wrong_type | units       |
      | LINE-C24 | false       | wrong_type | units       |
