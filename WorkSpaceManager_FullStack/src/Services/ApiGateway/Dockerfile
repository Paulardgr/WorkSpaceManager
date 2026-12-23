FROM mcr.microsoft.com/dotnet/sdk:8.0 AS build
WORKDIR /src
COPY ["src/Services/ApiGateway/ApiGateway.csproj", "src/Services/ApiGateway/"]
COPY ["src/Shared/DTOs/DTOs.csproj", "src/Shared/DTOs/"]
COPY ["src/Shared/Common/Common.csproj", "src/Shared/Common/"]
COPY ["src/Shared/Models/Models.csproj", "src/Shared/Models/"]
RUN dotnet restore "src/Services/ApiGateway/ApiGateway.csproj"
COPY . .
RUN dotnet publish "src/Services/ApiGateway/ApiGateway.csproj" -c Release -o /app/publish /p:UseAppHost=false

FROM mcr.microsoft.com/dotnet/aspnet:8.0 AS runtime
WORKDIR /app
EXPOSE 8080
ENV ASPNETCORE_URLS=http://+:8080
RUN apt-get update \
    && apt-get install -y --no-install-recommends curl \
    && rm -rf /var/lib/apt/lists/*
COPY --from=build /app/publish .
ENTRYPOINT ["dotnet", "WorkSpaceManager.ApiGateway.dll"]
