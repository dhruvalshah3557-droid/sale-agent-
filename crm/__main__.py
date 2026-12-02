"""python -m crm  — serve the Colour Diam CRM dashboard."""

import os

import uvicorn

if __name__ == "__main__":
    uvicorn.run(
        "crm.app:app",
        host=os.environ.get("HOST", "0.0.0.0"),
        port=int(os.environ.get("PORT", "8000")),
        reload=False,
    )
