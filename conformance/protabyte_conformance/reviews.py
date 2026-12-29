"""Who has reviewed which expected answers. Without that, nothing here is more than `unverified` (CORE-ORA-5, CORE-VER-3).

The records are kept apart from what they are about, in the form ps/reviews/0.1 of the Specification draft, so that a
review does not change the digest of the reviewed thing. The file is reviews.json beside spec.json, or any file that the
person who runs the verifier names. The tools never write one: they print the digests, and a person fills in the rest.
"""

import re

from . import documents

FORMAT = "ps/reviews/0.1"
TEXTS, CHECKS = "request-texts", "statement-checks"


class Reviews:
    """paths: one file for the capability, and one for each set that the operator adds. A file that is not there holds no reviews."""

    def __init__(self, paths=()):
        self.records, self.files = [], [path for path in paths if path.is_file()]
        for path in self.files:
            self.records += self._read(path)

    @staticmethod
    def _read(path):
        document = documents.members(documents.load(path), path.name, ("format", "reviews"))
        if document["format"] != FORMAT:
            raise documents.DocumentError(f"{path.name} has another format: {document['format']}")
        for record in document["reviews"]:
            documents.members(record, f"a record in {path.name}", ("case", "digest", "by", "on"), ("reviewerKind",))
            if not re.fullmatch("sha256:[0-9a-f]{64}", str(record["digest"])) or not re.fullmatch(r"\d{4}-\d\d-\d\d", str(record["on"])) or not str(record["by"]).strip():
                raise documents.DocumentError(f"the record for {record['case']} in {path.name} needs a digest, a name and a date")
            if record.get("reviewerKind", "human") not in ("human", "ai-system"):
                raise documents.DocumentError(f"reviewerKind is human or ai-system, not {record['reviewerKind']}")
        documents.no_repeats([f"{r['case']} by {r['by']}" for r in document["reviews"]], "the review of")
        return document["reviews"]

    def digests(self):
        return [documents.file_digest(path) for path in self.files]

    def missing(self, name, digest, author):
        """Why there is no valid review of this, or None if there is one. Authors cannot review their own answers."""
        records = [record for record in self.records if record["by"].strip().casefold() != str(author).strip().casefold()]
        if any(record["digest"] == f"sha256:{digest}" for record in records):
            return None
        return "changed-since-review" if any(record["case"] == name for record in records) else "not-reviewed"

    def reviewers(self):
        return sorted({f"{record['by']} ({record.get('reviewerKind', 'kind not stated')})" for record in self.records})
