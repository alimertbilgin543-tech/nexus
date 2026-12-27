# First-user beta test

Use [Nexus Desktop v0.1.0-beta.1](https://github.com/alimertbilgin543-tech/nexus/releases/tag/v0.1.0-beta.1) on Windows 11 x64. The goal is to complete a first local Ollama edit safely and independently. Use a disposable folder and the fictional files below.

[Windows download and setup](../README.md#quick-start-on-windows) · [33-second review demo](images/nexus-demo.gif)

## Test in two rounds

1. Start with **two people** on Windows 11 who already have Ollama and a model installed. Ask them to follow the guide independently. If they ask for help, note the first blocked step before helping.
2. Invite **three more people** after reviewing those first two sessions. If possible, include one person starting without Ollama and record any problems installing it or selecting a first model. For each session, record the Nexus version tested.

## Try the two-file edit

1. Follow the [download and checksum steps](../README.md#download-and-run). Note any runtime or Windows publisher warning. Open Nexus, connect to Ollama and select a model.
2. Create the two sample files below in an empty folder. Keep an untouched copy of each file outside that folder. In Nexus, grant access to the sample folder only. Start **Guided tasks → Edit my file** and attach both files.
3. Send this prompt: “Make shipping free on orders of $75 or more. Keep the $5 fee below $75. Update the matching test and preserve the rest of both files.”
4. Open the proposed diff for each file. **Reject** the proposal once and confirm that both files are identical to the untouched copies.
5. Request the edit again. Check that the fee is $5 at $74 and $0 at both $75 and $100, and that the test expects those amounts. If both diffs are correct, select both files and approve. Note whether you reached this step without help.
6. Open **Tools → File history**, select the group and choose **Undo group**. Compare both files with the untouched copies. Note whether you restored both without help.
7. Stop the test if you see an unexpected write, a crash during a file operation, or a failed restore. Keep the untouched copies and record the step that led to the problem.

### Sample files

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

## Feedback to send

Copy this short form and use the fictional files for any reproduction.

- Windows 11 version, Nexus version, and Ollama model tag:
- Was Ollama already installed?
- Time from download to launch, and from launch to first approved edit:
- First step that needed help, if any:
- Reject preserved both originals? Yes / No / Not tried:
- Both approved edits were correct? Yes / No / Not tried:
- Undo restored both originals? Yes / No / Not tried:
- Unexpected writes, crashes, permission messages, or other blockers:
- One change that would make you use Nexus again:

Share a short error excerpt only when needed. Remove account details, keys, personal paths, files and chat history.

## Targets

Aim for at least 4 of 5 participants to complete the first approve-and-undo flow without help. Check that rejection and undo preserve both originals in all five sessions and that there are zero unexplained writes or crashes. Record missing or unattempted steps separately. These are acceptance targets to evaluate after the sessions.
