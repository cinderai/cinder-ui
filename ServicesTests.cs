using System.Text.Json.Nodes;
using Cinder.Core;

namespace Cinder.Tests;

public class ServicesTests
{
    sealed class Fake() : ImageClient("http://x")
    {
        public JsonNode? Sent;

        public override Task<(byte[] Data, string Kind)> Request(string method, string path, double wait = 300, JsonNode? json = null, byte[]? data = null, string? contentType = null, CancellationToken ct = default)
        {
            Sent = json;
            return Task.FromResult(("png"u8.ToArray(), "image/png"));
        }
    }

    [Fact]
    public void Image_client_sends_refs()
    {
        var c = new Fake();
        c.Generate("hi", selfPortrait: true, refs: Enumerable.Repeat("a", 6).ToList(), refScale: 0.3).GetAwaiter().GetResult();
        Assert.True(Py.JsonDumps(c.Sent!["refs"]) == Py.JsonDumps(Enumerable.Repeat("a", 4)) && (double)c.Sent["ref_scale"]! == 0.3);
        c.Generate("hi").GetAwaiter().GetResult();
        Assert.True(!((JsonObject)c.Sent!).ContainsKey("refs") && ((int)c.Sent["width"]!, (int)c.Sent["height"]!) == (832, 1216));
    }
}
