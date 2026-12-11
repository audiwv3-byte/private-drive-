"""Payment boundary for the isolated Telegram order test. No live credentials accepted."""
from dataclasses import dataclass
from enum import Enum
from hmac import compare_digest
from uuid import UUID
import re

LEGACY_RETURN_ORIGIN='https://private-drive-mini-passenger-entry-qa.onrender.com'

class Denied(ValueError): pass
class Stage(str, Enum):
    OPEN='open'; CLAIMED='claimed'; PAID='paid'

@dataclass(frozen=True)
class Quote:
    order_id: UUID
    owner: int
    cents: int
    assigned_driver: str | None
    status: str
    passenger_confirmed: bool

def payable(quote: Quote, authenticated_owner: int) -> int:
    if type(authenticated_owner) is not int or authenticated_owner != quote.owner:
        raise Denied('order_not_found')
    if not quote.assigned_driver or quote.status != 'assigned' or not quote.passenger_confirmed:
        raise Denied('assignment_and_confirmation_required')
    if type(quote.cents) is not int or not 1 <= quote.cents <= 99999999:
        raise Denied('order_has_no_payable_eur_quote')
    return quote.cents

@dataclass(frozen=True)
class Attempt:
    order_id: UUID
    cents: int
    method: str
    provider_ref: str
    state: Stage=Stage.OPEN
    txid: str | None=None

def validate_lock(quote: Quote, actor: int, method: str, attempt: Attempt | None):
    cents=payable(quote,actor)
    if method not in ('stripe','crypto'):
        raise Denied('payment_method_unavailable')
    if attempt and (attempt.method!=method or attempt.order_id!=quote.order_id or attempt.cents!=cents):
        raise Denied('payment_already_locked')
    if attempt and attempt.state==Stage.PAID:
        raise Denied('already_paid')
    return cents

def checkout_request(quote: Quote, actor: int, held: Attempt | None, key: str, return_origin: str):
    """Build the Sandbox Checkout request from an authenticated order, not browser amounts."""
    cents=validate_lock(quote,actor,'stripe',held)
    if not key.startswith(('sk_test_','rk_test_')) or not re.fullmatch(r'[A-Za-z0-9_]+',key):
        raise Denied('stripe_sandbox_required')
    # No production origin or open redirect. Configure the QA route separately before use.
    if return_origin == LEGACY_RETURN_ORIGIN:
        return_path = '/mini-passenger-qa/'
    elif isinstance(return_origin, str) and re.fullmatch(
            r'https://private-drive-mini-payment-qa(?:-[a-z0-9]{4})?\.onrender\.com', return_origin):
        return_path = '/payment-qa/'
    else:
        raise Denied('qa_return_origin_required')
    return dict(
        idempotency_key=f'pd-mini-qa:{quote.order_id}:{cents}:eur',
        mode='payment',
        success_url=return_origin+return_path+'?payment=return',
        cancel_url=return_origin+return_path+'?payment=cancel',
        client_reference_id=str(quote.order_id),
        metadata={'pd_order_id':str(quote.order_id),'pd_flow':'mini_entry_qa'},
        line_items=[{'price_data':{'currency':'eur','unit_amount':cents,
                    'product_data':{'name':'PRIVATE DRIVE — QA trip'}},'quantity':1}])

def stripe_paid(attempt: Attempt, event: dict) -> bool:
    """Only call after Stripe SDK verification of the signed webhook body."""
    if attempt.method!='stripe' or event.get('livemode') is not False:
        return False
    if event.get('type') not in ('checkout.session.completed','checkout.session.async_payment_succeeded'):
        return False
    session=event.get('data',{}).get('object',{})
    meta=session.get('metadata') or {}
    return (session.get('id')==attempt.provider_ref and session.get('mode')=='payment'
            and session.get('payment_status')=='paid' and session.get('currency')=='eur'
            and session.get('livemode') is False and type(session.get('amount_total')) is int
            and session['amount_total']==attempt.cents and meta.get('pd_order_id')==str(attempt.order_id)
            and meta.get('pd_flow')=='mini_entry_qa')

def claim_crypto(quote: Quote, actor: int, attempt: Attempt, txid: str):
    validate_lock(quote,actor,'crypto',attempt)
    if not isinstance(txid,str) or not re.fullmatch(r'0x[0-9a-fA-F]{64}',txid):
        raise Denied('invalid_transaction_reference')
    txid=txid.lower()
    if attempt.txid and attempt.txid!=txid:
        raise Denied('different_transaction_already_claimed')
    return Attempt(attempt.order_id,attempt.cents,attempt.method,attempt.provider_ref,Stage.CLAIMED,txid)

def confirm_crypto(quote: Quote, attempt: Attempt, admin: bool, txid: str, verified_payment_ref: str):
    """The authenticated dispatcher must verify the transfer before providing its quote reference."""
    if admin is not True: raise Denied('dispatcher_required')
    validate_lock(quote,quote.owner,'crypto',attempt)
    if attempt.state!=Stage.CLAIMED or not attempt.txid or not isinstance(txid,str) or not isinstance(verified_payment_ref,str) or not compare_digest(attempt.txid,txid.lower()) or not compare_digest(attempt.provider_ref,verified_payment_ref):
        raise Denied('manual_verification_required')
    return Attempt(attempt.order_id,attempt.cents,attempt.method,attempt.provider_ref,Stage.PAID,attempt.txid)