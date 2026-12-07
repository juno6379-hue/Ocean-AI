"""Read-only, bounded document preview over an isolated database."""
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.api.routes_rag import router
from app.core.database import get_db
from app.models.domain import DocumentIndex


def test_indexed_document_preview_pages_are_bounded_exact_and_read_only():
    engine = create_engine('sqlite://', connect_args={'check_same_thread': False}, poolclass=StaticPool)
    DocumentIndex.__table__.create(engine)
    with Session(engine) as db:
        db.add_all([DocumentIndex(document_id='DOC-A', chunk_id=f'A-{n:04}', document_title='Preview fixture',
                                  document_type='technical', page_no=n + 1, chunk_text=f'Exact source {n}')
                    for n in range(205)])
        db.add(DocumentIndex(document_id='DOC-B', chunk_id='B-0000', document_title='Other document',
                             document_type='technical', page_no=1, chunk_text='Must not leak'))
        db.commit()
        app = FastAPI()
        app.include_router(router)
        app.dependency_overrides[get_db] = lambda: db
        with TestClient(app) as client:
            first = client.get('/api/rag/chunks/DOC-A').json()
            assert first['document_id'] == 'DOC-A' and first['total'] == 205
            assert first['limit'] == 100 and first['offset'] == 0
            assert len(first['chunks']) == 100
            assert first['chunks'][0]['chunk_text'] == 'Exact source 0'
            second = client.get('/api/rag/chunks/DOC-A?limit=100&offset=100').json()
            assert len(second['chunks']) == 100 and second['chunks'][0]['chunk_text'] == 'Exact source 100'
            last = client.get('/api/rag/chunks/DOC-A?limit=100&offset=200').json()
            assert len(last['chunks']) == 5 and last['total'] == 205
            assert all(row['document_id'] == 'DOC-A' for row in first['chunks'] + second['chunks'] + last['chunks'])
            assert client.get('/api/rag/chunks/DOC-A?limit=201').status_code == 422
            assert client.get('/api/rag/chunks/DOC-A?offset=-1').status_code == 422
            empty = client.get('/api/rag/chunks/MISSING').json()
            assert empty['chunks'] == [] and empty['total'] == 0
        assert db.query(DocumentIndex).count() == 206
    engine.dispose()
