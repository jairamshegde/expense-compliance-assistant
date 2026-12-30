import os

# DeepEval reads these when it is imported: no usage data leaves the machine, and it never loads
# .env by itself.
os.environ["DEEPEVAL_TELEMETRY_OPT_OUT"] = "1"
os.environ["DEEPEVAL_DISABLE_DOTENV"] = "1"
