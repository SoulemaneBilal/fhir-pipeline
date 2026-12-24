# Politique de sécurité fhir-pipeline

## 1. Versions supportées

| Version | Statut | Support sécurité |
|---------|--------|------------------|
| 0.1.0 (main) | Actif | ✅ Corrigé sur `main` |

Les versions antérieures ne reçoivent pas de correctifs de sécurité.

---

## 2. Signalement d'une vulnérabilité

Si vous découvrez une vulnérabilité de sécurité, **ne l'ouvrez pas en issue publique**.

Contactez directement l'équipe du projet via :
- Une [issue GitHub privée](https://github.com/SoulemaneBilal/fhir-pipeline/security/advisories) (GitHub Security Advisories), ou
- Par e-mail à l'adresse indiquée dans le README / le dépôt

Incluez dans votre signalement :
- Une description claire de la vulnérabilité
- Les étapes pour la reproduire
- L'impact potentiel (ex. fuite de données, exécution de code, contournement d'authentification)
- Une éventuelle proposition de correctif

L'équipe s'engage à accuser réception sous **5 jours ouvrés** et à vous tenir informé de l'avancement.

---

## 3. Mesures de sécurité déjà en place

| Domaine | Mesure |
|---------|--------|
| Secrets | Scan CI double : Python `secret_scanner` + Gitleaks (`.gitleaks.toml`) |
| Authentification | Bearer token sur HAPI FHIR, Basic Auth sur OpenHIM |
| Audit | Journal d'accès structuré (IHE ATNA) chaîné en SHA-256 (`logs/access_audit.jsonl`) |
| Pseudonymisation | HMAC-SHA256 salé par domaine, généralisation des quasi-identifiants |
| Données | 100 % synthétiques (`seed = 42`), aucune donnée réelle de patient |
| Variables d'environnement | `.env.example` gabarité, `.env` ignoré par Git, `security check-env` pour audit |
| Contrats IA | 10 schémas Pandera `strict=True`, audit zéro identifiant direct |

---

## 4. Gestion des secrets

- Ne jamais committer de clés, tokens ou mots de passe réels.
- Le fichier `.env.example` contient des valeurs `CHANGE_ME_*` à remplacer localement.
- `.env` est dans `.gitignore` et ne doit jamais être partagé.
- Le sel HMAC-SHA256 doit être généré avec `openssl rand -hex 32` et stocké dans `.env`.

---

## 5. Réponse aux incidents

En cas d'incident de sécurité confirmé :

1. **Évaluation** : l'équipe évalue la gravité et l'impact sous 48h.
2. **Correction** : un correctif est préparé et testé sur `main`.
3. **Publication** : une advisory GitHub est publiée avec le CVE si pertinent.
4. **Communication** : les utilisateurs sont informés via les release notes et le README.

---

## 6. Licence et données

Le code est sous licence Apache 2.0. Les données synthétiques sont sous CC BY 4.0. Cette politique de sécurité ne couvre pas les données tierces externes (SNOMED CT, Athena, etc.) qui ne sont pas redistribuées dans ce dépôt.

---

Dernière mise à jour : décembre 2026