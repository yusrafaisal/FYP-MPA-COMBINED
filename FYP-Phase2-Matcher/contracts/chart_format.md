# Format: patient chart as the matcher reads it

Any chart reader must return this shape. Today `matcher/chart_reader_synthea.py` builds it from a Synthea FHIR file. When Hamayel's converter is ready, a second small reader turns his format into this same shape, and nothing else in the matcher changes.

All dates are `YYYY-MM-DD` strings. Every item has a `ref` so the screen can show where the evidence came from: `{"resource_type", "resource_id", "path"}`.

```
patient:       {id, name, birth_date, sex}
conditions:    [{codes: [{system, code, display}], onset, abatement, status, ref}]
medications:   [{kind: "request" | "administration", rxnorm, display, date, status, stop_reason,
                 dose_value, dose_unit, period_days, requester, is_dose_record, ref}]
observations:  [{loinc, display, value, unit, date, ref}]
procedures:    [{snomed, display, date, ref}]
encounters:    [{class, type_codes: [..], date, practitioner, ref}]
coverage:      [{payer, date, ref}]
allergies:     [{codes: [{system, code, display}], date, ref}]
practitioners: {requester reference -> [NUCC specialty codes]}   (empty if no practitioner file was given)
```

Notes on the Synthea reader:
- `status` is the status when the chart was exported. Synthea gives no stop date, so "active on the request date" means: ordered on or before that date and still `active` (the answer keys use the same rule).
- `is_dose_record` marks the extra MedicationRequest that Synthea writes for each clinic dose, so they are not counted as new orders.
- `period_days` is the dosing interval (e.g. every 4 weeks = 28).
