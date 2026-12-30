package main

import (
	"math/big"
	"slices"
	"sort"
)

const largest = 9007199254740991 // 2^53 - 1

type outcome = map[string]any

func refuse(code string) outcome { return outcome{"kind": "error", "code": code} }

func refuseField(code, field string) outcome {
	return outcome{"kind": "error", "code": code, "field": field}
}

func answer(output map[string]any) outcome { return outcome{"kind": "output", "output": output} }

// A field without allowed texts is a whole number from min to max.
type field struct {
	name               string
	min, max           int64
	texts              []string
	optional, nullable bool
}

// Null and absent stay different: a null field is present with a nil number.
type inputs struct {
	numbers map[string]*int64
	texts   map[string]string
}

func (in inputs) number(name string) int64 { return *in.numbers[name] }

type capability struct {
	version string
	fields  []field
	decide  func(inputs) outcome
}

var capabilities = map[string]capability{
	"synthetic.worker-progress": {"1.0.0", []field{
		{name: "now_s", max: 100000000000},
		{name: "started_at_s", max: 100000000000},
		{name: "deadline_s", max: 100000000000},
		{name: "last_progress_at_s", max: 100000000000, optional: true, nullable: true},
		{name: "completed_units", max: 1000000000},
		{name: "total_units", min: 1, max: 1000000000},
		{name: "stall_after_s", min: 1, max: 2592000},
		{name: "reported_state", texts: []string{"running", "paused"}},
	}, workerProgress},
	"synthetic.sales-line-normalization": {"1.0.0", []field{
		{name: "units", max: largest, optional: true, nullable: true},
		{name: "unit_price_cents", max: largest},
		{name: "discount_cents", max: largest, optional: true},
	}, salesLine},
	"synthetic.investment-eligibility": {"1.0.0", []field{
		{name: "cost_cents", min: 1, max: 100000000000},
		{name: "monthly_return_cents", min: -100000000000, max: 100000000000},
		{name: "budget_cents", max: 100000000000},
		{name: "max_payback_months", min: 1, max: 600},
	}, investment},
}

// read checks a request's input in the order of the profile. It returns the first problem as an outcome.
func read(fields []field, given map[string]any) (inputs, outcome) {
	in := inputs{map[string]*int64{}, map[string]string{}}
	var unknown []string
	for name := range given {
		if !slices.ContainsFunc(fields, func(f field) bool { return f.name == name }) {
			unknown = append(unknown, name)
		}
	}
	if len(unknown) > 0 {
		sort.Strings(unknown) // The byte order of UTF-8 is the order of code points.
		return in, refuseField("unknown_field", unknown[0])
	}
	for _, f := range fields {
		value, present := given[f.name]
		if !present {
			if f.optional {
				continue
			}
			return in, refuseField("missing_field", f.name)
		}
		if value == nil {
			if !f.nullable {
				return in, refuseField("null_not_allowed", f.name)
			}
			in.numbers[f.name] = nil
			continue
		}
		if f.texts != nil {
			text, right := value.(string)
			if !right {
				return in, refuseField("wrong_type", f.name)
			}
			if !slices.Contains(f.texts, text) {
				return in, refuseField("value_not_allowed", f.name)
			}
			in.texts[f.name] = text
			continue
		}
		whole, right := value.(*big.Int)
		if !right {
			return in, refuseField("wrong_type", f.name)
		}
		if !whole.IsInt64() || whole.Int64() < f.min || whole.Int64() > f.max {
			return in, refuseField("out_of_range", f.name)
		}
		number := whole.Int64()
		in.numbers[f.name] = &number
	}
	return in, nil
}

func workerProgress(in inputs) outcome {
	now, started, deadline := in.number("now_s"), in.number("started_at_s"), in.number("deadline_s")
	completed, total := in.number("completed_units"), in.number("total_units")
	progress, seen := in.numbers["last_progress_at_s"]

	if completed > total { // WRK-002
		return refuse("completed_exceeds_total")
	}
	if now < started || deadline < started || progress != nil && (*progress < started || *progress > now) { // WRK-003
		return refuse("observation_out_of_order")
	}
	since := started
	if progress != nil {
		since = *progress
	}
	status := "on_track" // WRK-006
	switch {
	case completed == total:
		status = "completed"
	case now > deadline:
		status = "overdue"
	case in.texts["reported_state"] == "paused":
		status = "paused"
	case !seen:
		status = "unknown"
	case now-since > in.number("stall_after_s"):
		status = "stalled"
	}
	return answer(map[string]any{
		"status":              status,
		"percent_complete":    completed * 100 / total, // WRK-004
		"seconds_to_deadline": deadline - now,          // WRK-005
	})
}

func salesLine(in inputs) outcome {
	units, supplied := in.numbers["units"]
	if units == nil { // LINE-002, LINE-003
		status := "not_supplied"
		if supplied {
			status = "withheld"
		}
		return answer(map[string]any{"units_status": status, "gross_cents": nil, "net_cents": nil})
	}
	price := in.number("unit_price_cents")
	if *units > 0 && price > largest / *units { // LINE-006
		return refuse("numeric_overflow")
	}
	gross, discount := *units*price, int64(0)
	if given := in.numbers["discount_cents"]; given != nil {
		discount = *given
	}
	if discount > gross { // LINE-004
		return refuse("discount_exceeds_gross")
	}
	status := "counted"
	if *units == 0 {
		status = "zero"
	}
	return answer(map[string]any{"units_status": status, "gross_cents": gross, "net_cents": gross - discount})
}

func investment(in inputs) outcome {
	cost, monthly := in.number("cost_cents"), in.number("monthly_return_cents")
	var payback any // INV-002: null if the cost is never recovered
	var months int64
	if monthly > 0 {
		months = (cost + monthly - 1) / monthly
		payback = months
	}
	reason := "eligible" // INV-004
	switch {
	case cost > in.number("budget_cents"):
		reason = "over_budget"
	case monthly <= 0:
		reason = "no_positive_return"
	case months > in.number("max_payback_months"):
		reason = "payback_too_long"
	}
	return answer(map[string]any{"eligible": reason == "eligible", "payback_months": payback, "reason": reason})
}
