"""Child process: JSON request on stdin, JSON answer on stdout. Started by isolated.py."""
import base64
import json
import os
import sys


def main() -> None:
    answer = os.fdopen(os.dup(sys.stdout.fileno()), "w", encoding="utf-8")
    os.dup2(sys.stderr.fileno(), sys.stdout.fileno())  # library chatter must not corrupt the answer
    request = json.loads(sys.stdin.buffer.read())
    from field.extract.reader import read_document

    result = read_document([base64.b64decode(p) for p in request["pages"]],
                           request["doc_type"], request["llama_url"])
    json.dump(result.to_json(), answer, ensure_ascii=False)
    answer.flush()


if __name__ == "__main__":
    main()
