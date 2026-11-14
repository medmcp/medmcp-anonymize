"""What counts as identifying, in DICOM headers, JSON sidecars, tables and file names.

The DICOM side follows DICOM PS3.15 Annex E (the Basic Application Level
Confidentiality Profile); dicognito implements the replacement itself. The JSON
list covers the keys dcm2niix writes from those DICOM attributes. Tables and file
names have no standard, so the rules there are deliberately broad: a finding
costs a glance, a miss costs a leak.
"""

from __future__ import annotations

import re

# DICOM attributes whose value identifies a person, a place or a moment. Person
# names (VR PN) are caught by their VR wherever they are, sequences included.
DICOM_IDENTIFYING: frozenset[str] = frozenset(
    {
        "PatientName",
        "PatientID",
        "OtherPatientIDs",
        "OtherPatientIDsSequence",
        "OtherPatientNames",
        "PatientBirthDate",
        "PatientBirthTime",
        "PatientBirthName",
        "PatientMotherBirthName",
        "PatientAddress",
        "PatientTelephoneNumbers",
        "PatientTelecomInformation",
        "MedicalRecordLocator",
        "AccessionNumber",
        "StudyID",
        "InstitutionName",
        "InstitutionAddress",
        "InstitutionalDepartmentName",
        "StationName",
        "DeviceSerialNumber",
        "RequestingService",
        "IssuerOfPatientID",
        "MilitaryRank",
        "BranchOfService",
        "EthnicGroup",
        "Occupation",
        "CountryOfResidence",
        "RegionOfResidence",
    }
)
# Free text that often carries names, dates or clinical history typed by staff.
DICOM_FREE_TEXT: frozenset[str] = frozenset(
    {
        "ImageComments",
        "PatientComments",
        "StudyComments",
        "AdditionalPatientHistory",
        "AdmittingDiagnosesDescription",
        "RequestedProcedureComments",
        "ImagingServiceRequestComments",
        "InterpretationText",
        "TextComments",
        "TextString",
        "ContrastBolusAgent",
        "DerivationDescription",
        "PerformedProcedureStepDescription",
        "RequestedProcedureDescription",
        "ReasonForStudy",
        "ReasonForTheRequestedProcedure",
    }
)
# Descriptions that are kept but scrubbed of anything that looks like a date.
DICOM_DESCRIPTIONS: frozenset[str] = frozenset(
    {"StudyDescription", "SeriesDescription", "ProtocolName"}
)

# BIDS / dcm2niix sidecar keys that identify a person, a place or a device.
JSON_IDENTIFYING: frozenset[str] = frozenset(
    {
        "PatientName",
        "PatientID",
        "PatientBirthDate",
        "PatientBirthTime",
        "AccessionNumber",
        "StudyID",
        "InstitutionName",
        "InstitutionAddress",
        "InstitutionalDepartmentName",
        "ReferringPhysicianName",
        "PerformingPhysicianName",
        "OperatorsName",
        "StationName",
        "DeviceSerialNumber",
        "ImageComments",
        "PatientComments",
        "StudyComments",
    }
)
# Sidecar keys that carry a calendar date or time of day.
JSON_DATES: frozenset[str] = frozenset(
    {
        "AcquisitionDateTime",
        "AcquisitionDate",
        "AcquisitionTime",
        "StudyDate",
        "StudyTime",
        "SeriesDate",
        "SeriesTime",
        "ContentDate",
        "ContentTime",
        "InstanceCreationDate",
        "InstanceCreationTime",
    }
)
# UIDs can be looked up in the source PACS.
JSON_UIDS: frozenset[str] = frozenset(
    {"StudyInstanceUID", "SeriesInstanceUID", "SOPInstanceUID", "FrameOfReferenceUID"}
)

# Table columns that look identifying, matched on the normalised header.
TABLE_COLUMN = re.compile(
    r"^(?:.*\b)?(?:first|last|given|family|full|patient|pat|sur|maiden)?_?name$"
    r"|(?:^|_)(?:dob|birth_?date|date_?of_?birth|geburtsdatum|birthday)$"
    r"|(?:^|_)(?:mrn|medical_?record|record_?number|patient_?id|pid|kis|fallnummer|case_?number"
    r"|accession|insurance|ssn|social_?security|svnr|versicherten)(?:_?(?:no|nr|number|id))?$"
    r"|(?:^|_)(?:address|street|strasse|zip|postal_?code|plz|city|ort|phone|telephone|tel|mobile"
    r"|e_?mail|email|fax)$",
    re.IGNORECASE,
)

# The subset of identifying columns whose values name or number a person (not
# addresses or phone numbers): their values are searched for in paths and cells.
TABLE_NAME_OR_ID = re.compile(
    r"^(?:.*\b)?(?:first|last|given|family|full|patient|pat|sur|maiden)?_?name$"
    r"|(?:^|_)(?:mrn|medical_?record|record_?number|patient_?id|pid|kis|fallnummer|case_?number"
    r"|accession)(?:_?(?:no|nr|number|id))?$",
    re.IGNORECASE,
)

# Dates as people write them: 1999-09-23, 19990923, 23.09.1999, 09/23/1999, Sep1999.
DATE_PATTERN = re.compile(
    r"(?<!\d)(?:19|20)\d{2}[-_.]?(?:0[1-9]|1[0-2])[-_.]?(?:0[1-9]|[12]\d|3[01])(?!\d)"
    r"|(?<!\d)(?:0?[1-9]|[12]\d|3[01])[./-](?:0?[1-9]|1[0-2])[./-](?:19|20)\d{2}(?!\d)"
    r"|\b(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*[ _-]?(?:19|20)\d{2}\b",
    re.IGNORECASE,
)


def normalise_column(name: str) -> str:
    """A table header as ``lower_snake`` for matching."""
    return re.sub(r"[^0-9a-z]+", "_", name.strip().lower()).strip("_")


def mask(value: str) -> str:
    """Show that a value is there without showing it: first character and length."""
    text = value.strip()
    if not text:
        return ""
    return f"{text[0]}{'*' * min(len(text) - 1, 7)} ({len(text)} chars)"


def identifier_tokens(values: set[str]) -> set[str]:
    """Pieces of names and IDs worth searching for in file names and tables.

    Splits person names on DICOM's ``^`` and spaces; drops pieces too short or too
    common to mean anything on their own.
    """
    tokens: set[str] = set()
    for value in values:
        for piece in re.split(r"[\^\s,]+", value.strip()):
            if len(piece) >= 4 and not piece.isdigit():
                tokens.add(piece.lower())
            elif piece.isdigit() and len(piece) >= 6:
                tokens.add(piece)
        whole = value.strip().lower()
        if len(whole) >= 4:
            tokens.add(whole.replace("^", " ").strip())
    return tokens


# Emptied after dicognito's replacement: a fake but plausible name or institution
# cannot be told from a real one by anyone reading the file later.
DICOM_EMPTY_AFTER: tuple[str, ...] = (
    "ReferringPhysicianName",
    "PerformingPhysicianName",
    "OperatorsName",
    "NameOfPhysiciansReadingStudy",
    "PhysiciansOfRecord",
    "RequestingPhysician",
    "InstitutionName",
    "InstitutionAddress",
    "InstitutionalDepartmentName",
    "StationName",
    "DeviceSerialNumber",
    "PatientBirthDate",
    "PatientBirthTime",
    "PatientAddress",
    "PatientTelephoneNumbers",
    "OtherPatientNames",
    "PatientBirthName",
    "PatientMotherBirthName",
    "Occupation",
    "EthnicGroup",
    "MilitaryRank",
    "BranchOfService",
)
# Written into DeidentificationMethod; the scanner trusts only this marker.
MEDMCP_MARKER = "MEDMCP-ANONYMIZE"
