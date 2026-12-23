using System.IO;
using Xunit;

namespace WorkSpaceManager.IntegrationTests;

public class ApiGatewayConfigIntegrationTests
{
    [Fact]
    [Trait("Category", "Integration")]
    public void ApiGatewayDirectory_AndConfigExist()
    {
        var baseDir = AppContext.BaseDirectory;
        var gatewayDir = Path.GetFullPath(Path.Combine(
            baseDir,
            "../../../../../WorkSpaceManager_FullStack/src/Services/ApiGateway"));

        Assert.True(Directory.Exists(gatewayDir), $"No existe el directorio: {gatewayDir}");

        var hasConfig = File.Exists(Path.Combine(gatewayDir, "ocelot.json"))
            || File.Exists(Path.Combine(gatewayDir, "appsettings.json"))
            || File.Exists(Path.Combine(gatewayDir, "Program.cs"));

        Assert.True(hasConfig, "No se encontraron archivos de configuración esperados en ApiGateway.");
    }
}
