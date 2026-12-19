from fastapi import APIRouter, Depends, HTTPException

from app.schemas.account import (
    BankAccount,
    BankTransaction,
    ConnectedDigitalAssetBalance,
)
from app.services.account_service import AccountService
from app.services.iam_service import Identity, current_identity


router = APIRouter(prefix="/accounts", tags=["accounts"])
account_service = AccountService()


@router.get("", response_model=list[BankAccount])
def list_accounts(identity: Identity = Depends(current_identity)) -> list[BankAccount]:
    return account_service.list_accounts(identity)


@router.get(
    "/connected-digital-assets",
    response_model=list[ConnectedDigitalAssetBalance],
)
def list_connected_digital_asset_balances(identity: Identity = Depends(current_identity)) -> list[ConnectedDigitalAssetBalance]:
    return account_service.list_connected_digital_asset_balances(identity)


@router.get("/{account_id}/transactions", response_model=list[BankTransaction])
def list_account_transactions(account_id: str, identity: Identity = Depends(current_identity)) -> list[BankTransaction]:
    if "admin" not in identity.roles and identity.claims.get("account_ids", []) and account_id not in identity.claims["account_ids"]:
        raise HTTPException(status_code=403, detail="Resource ownership required")
    if "customer" in identity.roles and "admin" not in identity.roles and account_id not in identity.claims.get("account_ids", []):
        raise HTTPException(status_code=403, detail="Resource ownership required")
    return account_service.list_account_transactions(account_id)
