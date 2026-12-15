Profile: TogoObservation
Parent: Observation
Id: togo-observation
Title: "Profil Togo Observation (Signes Vitaux et Biologie)"
Description: "Profil national pour les signes vitaux, examens biologiques de laboratoire et mesures anthropométriques au Togo."
* ^url = "http://interop-sante.gouv.tg/fhir/StructureDefinition/togo-observation"
* ^status = #active
* status 1..1 MS
* category 0..* MS
* category from http://hl7.org/fhir/ValueSet/observation-category (extensible)
* code 1..1 MS
* code from $TG_VS_OBS (extensible)
* subject 1..1 MS
* subject only Reference(TogoPatient)
* encounter 0..1 MS
* encounter only Reference(TogoEncounter)
* effective[x] 0..1 MS
* value[x] only Quantity or CodeableConcept or string
* valueQuantity MS
* valueQuantity.value 1..1 MS
* valueQuantity.unit 1..1 MS
* valueQuantity.system 1..1 MS
* valueQuantity.system = $UCUM (exactly)
* valueQuantity.code 1..1 MS
* valueCodeableConcept MS
* valueString MS
* interpretation MS
* referenceRange MS
