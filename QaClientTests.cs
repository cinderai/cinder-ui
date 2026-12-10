using Cinder.Core;
using Cinder.Fakes;

namespace Cinder.Tests;

public partial class QaTests
{
    sealed class SlowModel(List<string> log, string name, IClock clock) : IModelService
    {
        public string Name { get; } = name;

        public async Task Load(CancellationToken ct = default)
        {
            await clock.Sleep(0.01, ct);
            log.Add("load " + Name);
        }

        public async Task Unload(CancellationToken ct = default)
        {
            await clock.Sleep(0.01, ct);
            log.Add("unload " + Name);
        }

        public Task<bool> Health(CancellationToken ct = default) => Task.FromResult(true);
    }

    static GpuManager Slowly(List<string> log, IClock clock, int budget = 16000) =>
        new(new[] { "llm", "image" }.ToDictionary(n => n, n => (IModelService)new SlowModel(log, n, clock)), budgetMb: budget);

    [Fact]
    public void Gpu_loads_never_overlap()
    {
        var v = new Vloop();
        var log = new List<string>();
        var gpu = Slowly(log, v.Clock);
        v.Run(() => Task.WhenAll(Aio.Spawn(() => gpu.Ensure("llm")), Aio.Spawn(() => gpu.Ensure("image")), Aio.Spawn(() => gpu.Ensure("llm"))));
        Assert.Equal(["load image", "load llm"], Py.Sorted(log));
        Assert.Equal(["image", "llm"], gpu.Resident);
        Assert.True(gpu.UsedMb() <= gpu.RoomMb());
    }

    [Fact]
    public void Image_keeps_llm_when_it_fits()
    {
        var v = new Vloop();
        var gpu = Slowly([], v.Clock, 24000);
        v.Run(() => gpu.Ensure("llm"));
        Assert.Empty(v.Run(() => gpu.Ensure("image")));
        Assert.Equal(["llm", "image"], gpu.Resident);
        var small = Slowly([], v.Clock, 17000);
        v.Run(() => small.Ensure("llm"));
        Assert.Empty(v.Run(() => small.Ensure("image")));
        Assert.Equal(["llm", "image"], small.Resident);
        var forced = Slowly([], v.Clock, 12000);
        v.Run(() => forced.Ensure("llm"));
        Assert.Equal(["llm"], v.Run(() => forced.Ensure("image", force: true)));
    }

    sealed class Stuck(IClock clock) : FakeLLM([])
    {
        public override async Task<System.Text.Json.Nodes.JsonObject> Chat(IReadOnlyList<System.Text.Json.Nodes.JsonObject> messages, System.Text.Json.Nodes.JsonArray? tools = null, bool? think = null, int? maxTokens = null, double? temperature = null, CancellationToken ct = default)
        {
            await clock.Sleep(5, ct);
            return new();
        }
    }

    [Fact]
    public void Slow_llm_times_out()
    {
        var b = new Bench();
        var result = b.Ask(new Agent(new Stuck(b.V.Clock), new Tools(b.Surface, b.Memory, b.Platform), "persona", b.Platform, timeout: 0.05), "x");
        Assert.Contains("timed out", result.Failed);
    }

    [Fact]
    public void Decider_has_examples_and_long_cooldown()
    {
        var v = new Vloop();
        var llm = new FakeLLM([Llm.Say("NO")]);
        var d = new Decider(llm, v.Platform);
        Assert.Equal(120, d.Cooldown);
        v.Run(() => d.ShouldSpeak(1, string.Join("\n", Enumerable.Range(0, 30).Select(i => Py.F("joe: line %d", i)))));
        var sent = llm.Calls[0].Messages;
        var answers = sent.Where(m => (string)m["role"]! == "assistant").Select(m => (string)m["content"]!).ToList();
        Assert.True(answers.Count(a => a == "YES") == 2 && answers.Count(a => a == "NO") == 4);
        Assert.EndsWith("LAST MESSAGE: joe: line 29", (string)sent[^1]["content"]!);
        Assert.DoesNotContain("line 17", (string)sent[^1]["content"]!);
    }
}
