import os


def main() -> None:
    import uvicorn

    uvicorn.run("order_intake.api:app", host="0.0.0.0", port=int(os.getenv("PORT", "8000")))
