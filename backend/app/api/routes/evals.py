from fastapi import APIRouter

from app.services import evals

router = APIRouter(prefix="/api/eval", tags=["evaluation"])


@router.post("/run")
def run_eval():
    """Run the tenant's test set and save the report."""
    return evals.run()


@router.get("/latest")
def eval_latest():
    return evals.latest() or {}
