class MockPayProvider:
    def create_payment(self, order_id, amount):
        return {"payment_id": f"MOCK-PAY-{order_id}", "status": "pending", "amount": amount}


class MockEsignProvider:
    def sign(self, contract_id, signer):
        return {"sign_provider": "mock", "sign_status": "signed",
                "signature_value": f"MOCK-SIG-{contract_id}",
                "signer_cert": "MOCK-CERT", "timestamp_token": "MOCK-TS"}


class MockInvoiceProvider:
    def issue(self, order_id, invoice):
        return {"invoice_no": f"MOCK-INV-{order_id}", "pdf_url": "", "status": "issued"}
    def void(self, invoice_no): return {"invoice_no": invoice_no, "status": "voided"}
    def red_flush(self, invoice_no, reason):
        return {"red_flush_no": f"RED-{invoice_no}", "status": "red_flushed"}


class MockRealnameProvider:
    def verify(self, name, id_number, consent):
        from app.crypto import hash_id, mask_id
        return {"verified": True, "provider_tx_id": f"MOCK-RN-{hash_id(id_number)[:8]}",
                "masked_id": mask_id(id_number)}


class MockSettlementProvider:
    def split(self, order_id, splits):
        return {"batch_id": f"mock-batch-{order_id}", "status": "submitted",
                "tx_ids": [f"mock-tx-{order_id}-{i}" for i in range(len(splits))]}
    def reconcile(self, batch_id):
        return {"batch_id": batch_id, "provider_total": None, "records": []}


class MockRegistrationProvider:
    def submit(self, dataset, ledger, applicant):
        import hashlib
        h = hashlib.sha256(f"{dataset['id']}|{dataset.get('content_root','')}".encode()).hexdigest()
        return {"authority": "MOCK-REGISTRY",
                "registration_id": f"MOCK-REG-{dataset['id']}-{h[:8]}",
                "cert_hash": h, "status": "registered", "cert_path": ""}


class MockNotaryProvider:
    def notarize(self, pack):
        import hashlib
        return {"notary_cert_no": f"MOCK-NOTARY-{pack['pack_id']}",
                "notary_hash": hashlib.sha256(str(pack).encode()).hexdigest(),
                "notarized_at": __import__("datetime").datetime.utcnow().isoformat() + "Z"}
