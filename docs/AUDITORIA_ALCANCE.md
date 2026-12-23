# Alcance de SBOM y exclusiones (Auditoría GPI-II)

- **Incluido (.NET):** inventario CycloneDX de la solución `WorkSpaceManager.sln` (`artifacts/sbom-dotnet.cdx.json`).
- **Incluido (WebApp):** inventario CycloneDX de `WorkSpaceManager_FullStack/src/WebApp` cuando exista `package-lock.json` (`artifacts/sbom-webapp.cdx.json`).
- **Excluido explícitamente:** `MobileApp` e imágenes base/infraestructura del host (no cubiertas por este job).
