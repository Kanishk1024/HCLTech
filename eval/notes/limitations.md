- The corpus is small and mostly synthetic, so the scores do not predict behaviour on a real policy library.
- Login is demo authentication: shared demo password pattern, no single sign-on, password change or session expiry.
- Grounded-answer and version accuracy check for required text in the answer. A correct answer worded differently
  can be marked wrong, and a wrong answer containing the string can be marked right.
- A section counts as correct when its heading contains the expected heading or the reverse.
- The failing pipeline step in the failure analysis is assigned by rules from the recorded results.
- Leak rate covers retrieved passages and citations. It cannot detect a restricted fact paraphrased in answer text.
- The audit log stores answer text, which can contain restricted facts; access to a row is limited to the asker and
  the administrator, and the database file itself is not encrypted.
