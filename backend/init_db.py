import asyncio
import os
from app.db.base import Base
from app.config import get_settings
from sqlalchemy.ext.asyncio import create_async_engine
import sqlite3

# Import models to register them with Base.metadata
from app.models import (
    Contract,
    ContractVersion,
    ContractClause,
    ContractVersionClauseAnalysis,
    ContractVersionExtraction,
    ContractExtractionBlock,
    ContractVersionStructure,
    ContractVersionNormalization,
    ContractNormalizedBlock,
    ContractStructureElement,
    ContractQualityWarning,
    ContractVersionQualityAssessment,
    ContractRiskFinding,
    ContractRiskFindingEvidence,
    ContractRiskReviewEvent,
    ContractVersionRiskAssessment,
    Client,
    Category,
    Tag,
    ContractClauseSourceSpan,
    ContractVersionClauseAnalysis,
)

async def init_db():
    settings = get_settings()
    print('Database URL:', settings.database_url)
    print('Working directory:', os.getcwd())
    print('Database file exists:', os.path.exists('test_integration.db'))
    
    # Check Base.metadata
    print('Base.metadata tables:', list(Base.metadata.tables.keys()))
    
    engine = create_async_engine(settings.database_url, echo=True)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    await engine.dispose()
    print('Tables created')

    conn = sqlite3.connect('test_integration.db')
    c = conn.cursor()
    c.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name")
    tables = c.fetchall()
    print('Number of tables:', len(tables))
    for t in tables:
        print(t[0])
    conn.close()

asyncio.run(init_db())