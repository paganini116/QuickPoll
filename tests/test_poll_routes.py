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


def test_create_poll_redirects_to_detail(client, db):
    response = create_poll(client)

    assert response.status_code == 302
    assert response.headers["Location"].endswith("/polls/1")

    poll = db.execute("SELECT question FROM polls WHERE id = 1").fetchone()
    assert poll["question"] == "Best fruit?"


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


def test_results_endpoint_requires_vote(client):
    create_poll(client)

    response = client.get("/polls/1/results")

    assert response.status_code == 403
    assert response.get_json() == {"error": "Vote required"}


def test_results_endpoint_returns_percentages_after_vote(client):
    create_poll(client)
    client.post("/polls/1/vote", data={"option_id": 1})

    response = client.get("/polls/1/results")
    payload = response.get_json()

    assert response.status_code == 200
    assert payload["total_votes"] == 1
    assert payload["options"][0]["percentage"] == 100.0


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
