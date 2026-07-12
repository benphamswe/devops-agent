"""
Quick smoke-test for the E2B sandbox tool.
Run from project root:
  python scripts/test_e2b_sandbox.py

Requires E2B_API_KEY in .env and at least one finding in the DB.
"""
import asyncio
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

# Load .env
from dotenv import load_dotenv
load_dotenv()

from app.infrastructure.tools.analysis.e2b_sandbox import run_analysis_in_sandbox

TEST_CODE = """\
import pandas as pd
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt

df = pd.read_csv('/data/findings.csv')
print(f"Total findings: {len(df)}")
print(df['severity'].value_counts().to_string())

# Chart
df['severity'].value_counts().plot(kind='bar', color=['#e74c3c','#e67e22','#f1c40f','#2ecc71','#3498db'])
plt.title('Severity Breakdown')
plt.xlabel('Severity')
plt.ylabel('Count')
plt.tight_layout()
plt.savefig('/charts/severity_breakdown.png')
print("Chart saved to /charts/severity_breakdown.png")
"""


async def main():
    print("Running E2B sandbox test...")
    result = await run_analysis_in_sandbox(
        code=TEST_CODE,
        channel_id="",   # empty = skip Slack upload
        thread_ts=None,
    )
    print("Output:", result["output"])
    print("Charts uploaded:", result["charts_uploaded"])
    if result["error"]:
        print("ERROR:", result["error"])
        sys.exit(1)
    print("OK")


asyncio.run(main())
