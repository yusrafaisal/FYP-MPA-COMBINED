import sqlite3
c=sqlite3.connect("pa_assistant.db")
print("RECORDS")
for r in c.execute("select record_id,base_id,version,status,in_use,source,created_at from rule_records where lower(drug) like \"%orencia%\" or lower(requested_ingredient) like \"%abatacept%\" order by base_id,version"): print(r)
print("LAST EVALUATIONS")
for r in c.execute("select evaluation_id,record_id,therapy_phase,created_at from evaluations order by created_at desc limit 5"): print(r)
