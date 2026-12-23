def job(**updates):
    a = dict(schema="secondary-assignment-v1", stage="SECONDARY", worker_id="21",
             task_id="2001", attempt_id="3001", lease_epoch="3", corp_code="99999999",
             receipt_no="20260814999999", version_id="101", input_result_id="501",
             input_validity_version="1", input_manifest_ref="manifest.json",
             input_hash="a"*64, release_id="12", policy_version="secondary-v1",
             accept_by="2035-01-01T00:00:15.000000Z", lease_until="2035-01-01T00:05:00.000000Z",
             run_until="2035-01-01T00:20:00.000000Z", resume=None)
    return a | updates
