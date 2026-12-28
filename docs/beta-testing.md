# Beta feedback

Recruit five Windows/Ollama users after the approved beta becomes available. Use a disposable workspace with fictional files.

1. Download the official portable ZIP, verify the checksum, extract all files, check the official Microsoft VC++ x64 runtime prerequisite and open Nexus. Verify that voice and general web-search controls are visibly unavailable. Record download-to-launch time and any security warnings.
2. Start with Ollama stopped. Try setup, start Ollama and refresh. Select an installed model. If there are no installed models, inspect the library; download only if desired.
3. Create `shipping.py` and `test_shipping.py` as below. Attach both with Guided tasks → Edit my file. Ask the model to make shipping free at $75 or more, keep the $5 fee below that, and update the test.
4. Review the changes. Reject once and confirm the originals remain. Repeat, approve both proposed changes, inspect the resulting files and verify the boundary values.
5. Use Tools → File history to undo the group. Confirm both files equal their original contents. Quit Nexus.

`shipping.py`

```python
def shipping(total):
    return 0 if total >= 100 else 5
```

`test_shipping.py`

```python
from shipping import shipping

def test_shipping():
    assert shipping(74) == 5
    assert shipping(75) == 5
    assert shipping(100) == 0
```

| Question | Answer |
| --- | --- |
| Windows edition/version and model tag | |
| Time to launch, first response and first approved edit | |
| Setup completed without help? | |
| Diff and proposed content understandable? | |
| Rejection left both files unchanged? | |
| Approved edits correct? | |
| Undo restored both originals? | |
| Crashes, errors or confusing steps? | |
| One thing that would make you use Nexus again | |

Target at least 4/5 users completing the task unaided, 5/5 preserving originals on cancellation and restoring them on undo, and zero unexplained writes or crashes. Report anonymized times and counts. Avoid publishing credentials, real filesystem paths, private files or chat histories.
