import uvicorn

from model_loader import app


if __name__ == "__main__":
	uvicorn.run(app, host="0.0.0.0", port=2000, reload=False)