Profile: TogoPatient
Parent: Patient
Id: togo-patient
Title: "Profil TogoPatient - Patient National Togolais"
Description: "Profil national patient avec slicing multi-identifiants (MPI, IPP local, NNI civil) et extensions démographiques togolaises."
* ^url = "http://interop-sante.gouv.tg/fhir/StructureDefinition/togo-patient"
* ^status = #active

// Slicing des identifiants
* identifier ^slicing.discriminator.type = #value
* identifier ^slicing.discriminator.path = "system"
* identifier ^slicing.rules = #open
* identifier ^slicing.description = "Slicing multi-identifiants (MPI, IPP local, NNI)"
* identifier contains
    mpi 0..1 MS and
    local 0..* MS and
    nni 0..1 MS

* identifier[mpi].system = $PATIENT_MPI (exactly)
* identifier[mpi].system 1..1
* identifier[mpi].value 1..1
* identifier[mpi] ^short = "Identifiant Maître Patient (MPI Splink)"

* identifier[local].system = $PATIENT_LOCAL (exactly)
* identifier[local].system 1..1
* identifier[local].value 1..1
* identifier[local] ^short = "Identifiant Permanent du Patient (IPP local)"

* identifier[nni].system = $PATIENT_NNI (exactly)
* identifier[nni].system 1..1
* identifier[nni].value 1..1
* identifier[nni] ^short = "Numéro National d'Identification civil"

// Démographie
* name 0..* MS
* name.family 0..1 MS
* name.given 0..* MS
* gender 1..1 MS
* gender from http://hl7.org/fhir/ValueSet/administrative-gender (required)
* birthDate 0..1 MS
* birthDate.extension contains EstimatedAgePrecision named estimatedAgePrecision 0..1 MS
* address 0..* MS
* address.city 0..1 MS
* address.district 0..1 MS
* address.state 0..1 MS
* address.country 0..1 MS
* address.extension contains HealthDistrictReference named healthDistrict 0..1 MS
* telecom 0..* MS
* extension contains ConsentMode named consentMode 0..1 MS
* extension contains EstimatedAgePrecision named estimatedAgePrecisionRoot 0..1 MS
