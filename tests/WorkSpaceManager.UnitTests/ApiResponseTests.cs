using WorkSpaceManager.Shared.Common;
using Xunit;

namespace WorkSpaceManager.UnitTests;

public class ApiResponseTests
{
    [Fact]
    public void SuccessResponse_SetsExpectedProperties()
    {
        var response = ApiResponse<string>.SuccessResponse("ok", "Operacion completada");

        Assert.NotNull(response);
        Assert.True(response.Success);
    }
}
