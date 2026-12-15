Profile: TogoLocation
Parent: Location
Id: togo-location
Title: "Profil TogoLocation - Formation Sanitaire et Lieu Géographique"
Description: "Profil national pour les formations sanitaires physiques (FOSA) géoréférencées (GPS) et catégorisées selon la pyramide sanitaire."
* ^url = "http://interop-sante.gouv.tg/fhir/StructureDefinition/togo-location"
* ^status = #active

// Slicing des identifiants
* identifier ^slicing.discriminator.type = #value
* identifier ^slicing.discriminator.path = "system"
* identifier ^slicing.rules = #open
* identifier ^slicing.description = "Slicing des identifiants FOSA"
* identifier contains
    facilityId 0..* MS

* identifier[facilityId].system = $FACILITY (exactly)
* identifier[facilityId].system 1..1
* identifier[facilityId].value 1..1
* identifier[facilityId] ^short = "Identifiant national FOSA"

* status 0..1 MS
* name 1..1 MS
* type 0..* MS
* type from TogoFacilityCategoryVS (extensible)
* address 0..1 MS
* address.district 0..1 MS
* address.state 0..1 MS
* position 0..1 MS
* position.latitude 1..1 MS
* position.longitude 1..1 MS
* managingOrganization 0..1 MS
* managingOrganization only Reference(TogoOrganization)
* extension contains
    LocalFacilityIdentifier named localFacilityId 0..1 MS and
    HealthDistrictReference named healthDistrict 0..1 MS
