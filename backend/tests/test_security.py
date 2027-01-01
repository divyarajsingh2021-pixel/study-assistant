def test_admin_can_list_users_with_recovery_codes(client, auth_headers):
    res = client.get("/api/auth/users", headers=auth_headers)
    assert res.status_code == 200
    users = res.json()
    assert len(users) >= 5
    assert "recovery_code" in users[0]


def test_student_cannot_access_admin_routes(client, student_headers):
    # Cannot list users
    res = client.get("/api/auth/users", headers=student_headers)
    assert res.status_code == 403

    # Cannot delete user
    res = client.delete("/api/auth/users/student2", headers=student_headers)
    assert res.status_code == 403

    # Cannot change another user's password
    res = client.post(
        "/api/auth/change-password",
        headers=student_headers,
        json={"username": "student2", "current_password": "study123", "new_password": "hacked"},
    )
    assert res.status_code == 403


def test_cross_user_document_isolation(client, student_headers, sample_pdf_bytes):
    # Student 1 logs in and uploads doc
    upload_res = client.post(
        "/api/upload",
        headers=student_headers,
        files={"file": ("Student1_Private_Notes.pdf", sample_pdf_bytes, "application/pdf")},
    )
    assert upload_res.status_code == 200
    s1_doc_id = upload_res.json()["id"]

    # Student 2 logs in
    s2_login = client.post("/api/auth/login", json={"username": "student2", "password": "study123"})
    assert s2_login.status_code == 200
    s2_headers = {"Authorization": f"Bearer {s2_login.json()['token']}"}

    # Student 2 cannot see Student 1's doc in list
    s2_docs = client.get("/api/documents", headers=s2_headers).json()["documents"]
    assert not any(d["id"] == s1_doc_id for d in s2_docs)

    # Student 2 cannot download Student 1's doc
    dl_res = client.get(f"/api/documents/{s1_doc_id}/download", headers=s2_headers)
    assert dl_res.status_code in [403, 404]

    # Student 2 cannot delete Student 1's doc
    del_res = client.delete(f"/api/documents/{s1_doc_id}", headers=s2_headers)
    assert del_res.status_code in [403, 404]

    # Student 2 cannot generate quiz on Student 1's doc
    quiz_res = client.post(
        "/api/quiz/generate",
        headers=s2_headers,
        json={"document_id": s1_doc_id, "num_questions": 3},
    )
    assert quiz_res.status_code in [403, 404]

    # Student 2 cannot generate revision on Student 1's doc
    rev_res = client.post(
        "/api/revision/generate", headers=s2_headers, json={"document_id": s1_doc_id}
    )
    assert rev_res.status_code in [403, 404]


def test_x_user_id_header_auth_bypass_blocked(client):
    res = client.get("/api/auth/users", headers={"X-User-Id": "usr_admin"})
    assert res.status_code == 401

    res_docs = client.get("/api/documents", headers={"X-User-Id": "usr_admin"})
    assert res_docs.status_code == 401


def test_forged_bearer_token_blocked(client):
    for forged in ("token_admin", "token_admin_anything", "token_student1"):
        res = client.get("/api/documents", headers={"Authorization": f"Bearer {forged}"})
        assert res.status_code == 401


def test_forgot_password_rejects_email_only(client):
    res = client.post(
        "/api/auth/forgot-password",
        json={
            "username": "admin",
            "recovery_input": "admin@studyassistant.ai",
            "new_password": "hacked_password",
        },
    )
    assert res.status_code == 400


def test_unauthenticated_health_hides_document_count(client, auth_headers, sample_pdf_bytes):
    upload = client.post(
        "/api/upload",
        headers=auth_headers,
        files={"file": ("Private.pdf", sample_pdf_bytes, "application/pdf")},
    )
    assert upload.status_code == 200
    assert client.get("/api/health").json()["document_count"] == 0
    assert client.get("/api/health", headers=auth_headers).json()["document_count"] == 1


def test_quiz_submit_bounds_validation(client, auth_headers):
    for payload in (
        {"quiz_id": "q1", "document_id": "d1", "score": 6, "total_questions": 5},
        {"quiz_id": "q1", "document_id": "d1", "score": -1, "total_questions": 5},
        {"quiz_id": "q1", "document_id": "d1", "score": 0, "total_questions": 0},
    ):
        res = client.post("/api/quiz/submit", headers=auth_headers, json=payload)
        assert res.status_code == 422


def test_settings_url_validation_and_key_preservation(client, auth_headers):
    from app.config import settings

    bad = client.post(
        "/api/settings",
        headers=auth_headers,
        json={"ollama_base_url": "file:///etc/passwd"},
    )
    assert bad.status_code == 400

    settings.groq_api_key = "gsk_test_existing_key_12345"
    ok = client.post(
        "/api/settings",
        headers=auth_headers,
        json={"ollama_base_url": "http://127.0.0.1:11434/", "groq_api_key": ""},
    )
    assert ok.status_code == 200
    assert settings.ollama_base_url == "http://127.0.0.1:11434"
    assert settings.groq_api_key == "gsk_test_existing_key_12345"


def test_split_long_sentence_respects_chunk_size():
    from app.services.vector_service import vector_service

    huge = "a" * 2500
    chunks = vector_service._split_into_chunks(huge, chunk_size=800, overlap=100)
    assert len(chunks) >= 3
    assert all(len(c) <= 800 for c in chunks)
