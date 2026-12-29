# Explains the behavior to people. Nothing here is executed. The tags link to
# requirements, and the tables are compared with fixtures.json and oracle.json.
@capability:synthetic.worker-progress @version:1.0.0
Feature: Worker progress and deadline check
  A worker is only called healthy when there is evidence that it is.

  @WRK-005 @WRK-006
  Scenario Outline: The deadline itself is not late
    Given a worker that is 40 percent done
    When it is observed around its deadline of 5000
    Then it is overdue only after the deadline has passed

    Examples:
      | case    | input.now_s | output.status | output.seconds_to_deadline |
      | WRK-C04 | 5000        | on_track      | 0                          |
      | WRK-C05 | 5001        | overdue       | -1                         |

  @WRK-006 @WRK-007
  Scenario Outline: Missing evidence is not the same as no progress
    Given a worker with a stall limit of 300 seconds
    When it is observed at 2000
    Then a missing progress time is reported as unknown
    And a null progress time is measured from the start

    Examples:
      | case    | input.last_progress_at_s | output.status |
      | WRK-C06 | 1700                     | on_track      |
      | WRK-C07 | 1699                     | stalled       |
      | WRK-C08 | absent                   | unknown       |
      | WRK-C09 | null                     | stalled       |

  @WRK-004 @WRK-008
  Scenario Outline: 100 percent means finished
    Given a worker that is nearly done
    When it is observed
    Then its progress is rounded down

    Examples:
      | case    | input.completed_units | input.total_units | output.percent_complete | output.status |
      | WRK-C17 | 999                   | 1000              | 99                      | on_track      |
      | WRK-C02 | 100                   | 100               | 100                     | completed     |

  @WRK-002 @WRK-003
  Scenario Outline: Contradictory observations are rejected
    Given an observation that cannot be true
    When it is checked
    Then it is rejected, and an impossible count is named first

    Examples:
      | case    | input.now_s | input.completed_units | error.code               |
      | WRK-C20 | 2000        | 101                   | completed_exceeds_total  |
      | WRK-C22 | 999         | 0                     | observation_out_of_order |
      | WRK-C21 | 999         | 101                   | completed_exceeds_total  |

  @WRK-001
  Scenario Outline: The reported state must be a known word
    Given a worker that reports its own state
    When it is observed
    Then any other word is refused

    Examples:
      | case    | input.reported_state | error.code        | error.field    |
      | WRK-C27 | crashed              | value_not_allowed | reported_state |
      | WRK-C28 | Running              | value_not_allowed | reported_state |
