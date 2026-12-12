# Separate model processing from evidence

Use a deterministic local baseline and permit an explicitly configured regional Azure model to classify a question into a bounded intent. Keep numeric evidence out of model requests. This limits open-ended analysis and makes regional service loss survivable without sending content elsewhere.
