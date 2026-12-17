param([string]$phase = "initial")

$p = "patients\Patients-FHIR-ra\Armand155_Rath779_95e9ad10-f7c2-5a1e-84a9-9edf73d8c61a.json"
$d = "patients\Patients-FHIR-ra"

"===== NEW (approved) ====="
python FYP-Phase2-Matcher\scripts\evaluate_patient.py $p --practitioners $d --phase $phase --sorted test_sorted

"===== CLAUDE (old) ====="
python FYP-Phase2-Matcher\scripts\evaluate_patient.py $p --practitioners $d --phase $phase --sorted test_sorted_claude