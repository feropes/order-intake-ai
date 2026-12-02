def main() -> None:
    import uvicorn

    uvicorn.run("order_intake.api:app", host="0.0.0.0", port=8000)
