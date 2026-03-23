def create_poll(client):
    response = client.post(
        "/polls",
        data={
            "question": "Best fruit?",
            "options": ["Apple", "Banana", "Orange"],
        },
        follow_redirects=False,
    )

    return response


def create_second_session(app):
    return app.test_client()


def test_create_poll_redirects_to_detail(client, db):
    response = create_poll(client)

    assert response.status_code == 302
    assert response.headers["Location"].endswith("/polls/1")

    poll = db.execute("SELECT question FROM polls WHERE id = 1").fetchone()
    assert poll["question"] == "Best fruit?"


def test_create_poll_rejects_blank_question(client, db):
    response = client.post(
        "/polls",
        data={"question": "   ", "options": ["Yes", "No"]},
        follow_redirects=True,
    )
    poll_count = db.execute("SELECT COUNT(*) AS count FROM polls").fetchone()["count"]
    page = response.get_data(as_text=True)

    assert response.status_code == 200
    assert poll_count == 0
    assert "A poll question is required." in page


def test_create_poll_requires_two_non_empty_options(client, db):
    response = client.post(
        "/polls",
        data={"question": "Ship it?", "options": ["Yes", "   ", ""]},
        follow_redirects=True,
    )
    poll_count = db.execute("SELECT COUNT(*) AS count FROM polls").fetchone()["count"]
    page = response.get_data(as_text=True)

    assert response.status_code == 200
    assert poll_count == 0
    assert "At least two options are required." in page


def test_create_poll_rejects_duplicate_options_ignoring_case(client, db):
    response = client.post(
        "/polls",
        data={"question": "Ship it?", "options": ["Yes", "yes"]},
        follow_redirects=True,
    )
    poll_count = db.execute("SELECT COUNT(*) AS count FROM polls").fetchone()["count"]
    page = response.get_data(as_text=True)

    assert response.status_code == 200
    assert poll_count == 0
    assert "Options must be unique." in page


def test_create_poll_trims_inputs_and_skips_blank_options(client, db):
    response = client.post(
        "/polls",
        data={
            "question": "  Best fruit?  ",
            "options": ["  Apple  ", " Banana ", "   ", ""],
        },
        follow_redirects=False,
    )
    poll = db.execute("SELECT question FROM polls WHERE id = 1").fetchone()
    options = db.execute(
        """
        SELECT option_number, option_text
        FROM poll_options
        WHERE poll_id = 1
        ORDER BY option_number ASC
        """
    ).fetchall()

    assert response.status_code == 302
    assert poll["question"] == "Best fruit?"
    assert [(row["option_number"], row["option_text"]) for row in options] == [
        (1, "Apple"),
        (2, "Banana"),
    ]


def test_poll_detail_hides_results_before_vote(client):
    create_poll(client)

    response = client.get("/polls/1")
    page = response.get_data(as_text=True)

    assert response.status_code == 200
    assert "Best fruit?" in page
    assert "Apple" in page
    assert "%" not in page


def test_vote_shows_results_after_vote(client):
    create_poll(client)

    response = client.post(
        "/polls/1/vote",
        data={"option_id": 1},
        follow_redirects=True,
    )
    page = response.get_data(as_text=True)

    assert response.status_code == 200
    assert "100.0%" in page
    assert "1 vote" in page


def test_missing_poll_returns_404(client):
    response = client.get("/polls/999")

    assert response.status_code == 404


def test_vote_on_missing_poll_returns_404(client):
    response = client.post("/polls/999/vote", data={"option_id": 1})

    assert response.status_code == 404


def test_vote_without_option_returns_400(client):
    create_poll(client)

    response = client.post("/polls/1/vote", data={})

    assert response.status_code == 400


def test_vote_rejects_option_from_another_poll(client):
    create_poll(client)
    client.post(
        "/polls",
        data={
            "question": "Best drink?",
            "options": ["Water", "Tea"],
        },
    )

    response = client.post("/polls/1/vote", data={"option_id": 4})

    assert response.status_code == 400


def test_results_endpoint_requires_vote(client):
    create_poll(client)

    response = client.get("/polls/1/results")

    assert response.status_code == 200
    assert response.get_json() == {
        "results_available": False,
        "message": "Vote required",
    }


def test_results_endpoint_returns_percentages_after_vote(client):
    create_poll(client)
    client.post("/polls/1/vote", data={"option_id": 1})

    response = client.get("/polls/1/results")
    payload = response.get_json()

    assert response.status_code == 200
    assert payload["total_votes"] == 1
    assert payload["options"][0]["percentage"] == 100.0


def test_fresh_session_cannot_see_results_before_voting(app, client):
    create_poll(client)
    client.post("/polls/1/vote", data={"option_id": 1})

    second_client = create_second_session(app)
    response = second_client.get("/polls/1/results")

    assert response.status_code == 200
    assert response.get_json()["results_available"] is False


def test_second_session_can_vote_and_results_percentages_are_correct(app, client):
    create_poll(client)
    client.post("/polls/1/vote", data={"option_id": 1})

    second_client = create_second_session(app)
    second_client.post("/polls/1/vote", data={"option_id": 2})

    first_response = client.get("/polls/1/results")
    second_response = second_client.get("/polls/1/results")

    first_payload = first_response.get_json()
    second_payload = second_response.get_json()

    assert first_payload["total_votes"] == 2
    assert first_payload["options"][0]["percentage"] == 50.0
    assert first_payload["options"][1]["percentage"] == 50.0
    assert second_payload == first_payload


def test_duplicate_vote_is_blocked_in_same_session(client, db):
    create_poll(client)

    first_response = client.post("/polls/1/vote", data={"option_id": 1})
    second_response = client.post(
        "/polls/1/vote",
        data={"option_id": 2},
        follow_redirects=True,
    )

    vote_count = db.execute("SELECT COUNT(*) AS count FROM votes").fetchone()["count"]
    page = second_response.get_data(as_text=True)

    assert first_response.status_code == 302
    assert vote_count == 1
    assert "already voted" in page
