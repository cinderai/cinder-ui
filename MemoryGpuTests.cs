using Cinder.Core;
using Cinder.Fakes;

namespace Cinder.Tests;

public class MemoryGpuTests
{
    class FakeModel(List<string> log, string name) : IModelService
    {
        public readonly List<string> Log = log;

        public string Name { get; } = name;

        public virtual Task Load(CancellationToken ct = default)
        {
            Log.Add("load " + Name);
            return Task.CompletedTask;
        }

        public Task Unload(CancellationToken ct = default)
        {
            Log.Add("unload " + Name);
            return Task.CompletedTask;
        }

        public Task<bool> Health(CancellationToken ct = default) => Task.FromResult(true);
    }

    class Slow(List<string> log, string name, Signal gate) : FakeModel(log, name)
    {
        public override async Task Load(CancellationToken ct = default)
        {
            await gate.Wait();
            Log.Add("load slow");
        }
    }

    class Broken(List<string> log, string name) : FakeModel(log, name)
    {
        public override Task Load(CancellationToken ct = default) => throw new RuntimeError("boom");
    }

    static readonly Dictionary<string, int> Sizes = new() { ["llm"] = 5500, ["image"] = 11000, ["whisper"] = 1500, ["tts"] = 3000 };

    static (GpuManager, List<string>) Make(Dictionary<string, int>? sizes = null, bool real = false)
    {
        var log = new List<string>();
        var clients = new[] { "llm", "image", "whisper", "tts" }.ToDictionary(n => n, n => (IModelService)new FakeModel(log, n));
        return (new GpuManager(clients, sizes: real ? null : sizes ?? Sizes), log);
    }

    static T Run<T>(Task<T> t) => t.GetAwaiter().GetResult();

    static void Run(Task t) => t.GetAwaiter().GetResult();

    [Fact]
    public void Fts_search_and_exclude()
    {
        using var memory = new Memory(":memory:");
        var a = memory.LogMessage(10, 1, "mia", "i love ramen soup");
        memory.LogMessage(10, 2, "joe", "nothing here");
        memory.LogMessage(11, 2, "joe", "ramen in another channel");
        Assert.Equal([a], memory.Search("ramen", channelId: 10).Select(r => r.Long("id")));
        Assert.Empty(memory.Search("ramen", channelId: 10, excludeIds: [a]));
        Assert.Empty(memory.Search("!!!"));
    }

    [Fact]
    public void Fact_dedupe_and_wipe()
    {
        using var memory = new Memory(":memory:");
        Assert.Equal(memory.AddFact("x likes y"), memory.AddFact("x likes y"));
        memory.WipeFacts();
        Assert.Equal(0, memory.Count("facts"));
        Assert.Empty(memory.SearchFacts("likes"));
    }

    [Fact]
    public void Gpu_evicts()
    {
        var (gpu, log) = Make();
        Run(gpu.Ensure("llm"));
        Run(gpu.Ensure("whisper"));
        Run(gpu.Ensure("tts"));
        Assert.Equal(10000, gpu.UsedMb());
        var evicted = Run(gpu.Ensure("image"));
        Assert.Equal(["whisper", "tts"], evicted);
        Assert.Equal(["llm", "image"], gpu.Resident);
        Assert.DoesNotContain("unload llm", log);
    }

    [Fact]
    public void Gpu_llm_only_goes_when_forced()
    {
        var (gpu, log) = Make();
        Run(gpu.Ensure("llm"));
        Run(gpu.Ensure("image"));
        Assert.Equal(["llm", "image"], gpu.Resident);
        Run(gpu.Ensure("tts"));
        Assert.DoesNotContain("unload llm", log);
        (gpu, log) = Make();
        Run(gpu.Ensure("llm"));
        Assert.Equal(["llm"], Run(gpu.Ensure("image", force: true)));
        Assert.Equal(["image"], gpu.Resident);
    }

    [Fact]
    public void Gpu_real_sizes_keep_llm_while_drawing()
    {
        var (gpu, log) = Make(real: true);
        foreach (var name in new[] { "llm", "whisper", "image" }) Run(gpu.Ensure(name));
        Assert.Equal(["llm", "whisper", "image"], gpu.Resident);
        Assert.Equal(["load llm", "load whisper", "load image"], log);
    }

    [Fact]
    public void Gpu_load_does_not_hold_the_lock()
    {
        var v = new Vloop();
        var log = v.Run(async () =>
        {
            var log = new List<string>();
            var gate = new Signal();
            var clients = new Dictionary<string, IModelService> { ["llm"] = new FakeModel(log, "llm"), ["image"] = new Slow(log, "image", gate) };
            var gpu = new GpuManager(clients, sizes: Sizes);
            await gpu.Ensure("llm");
            var drawing = Aio.Spawn(() => gpu.Ensure("image"));
            await v.Clock.Sleep(0);
            await v.Clock.WaitFor(_ => gpu.Ensure("llm"), 1);
            gate.Set();
            await drawing;
            return log;
        });
        Assert.Equal(["load llm", "load slow"], log);
    }

    [Fact]
    public void Gpu_failed_load_is_not_resident()
    {
        var gpu = new GpuManager(new Dictionary<string, IModelService> { ["image"] = new Broken([], "image") }, sizes: Sizes);
        try
        {
            Run(gpu.Ensure("image"));
        }
        catch (RuntimeError)
        {
        }
        Assert.Empty(gpu.Resident);
    }

    [Fact]
    public void Gpu_release()
    {
        var (gpu, log) = Make();
        Run(gpu.Ensure("llm"));
        Run(gpu.Ensure("llm"));
        Assert.Equal(["load llm"], log);
        Run(gpu.ReleaseAll());
        Assert.Empty(gpu.Resident);
    }

    [Fact]
    public void Gpu_never_evicts_a_model_while_it_loads()
    {
        var v = new Vloop();
        var (log, resident) = v.Run(async () =>
        {
            var log = new List<string>();
            var gate = new Signal();
            var clients = new Dictionary<string, IModelService> { ["image"] = new Slow(log, "image", gate), ["tts"] = new FakeModel(log, "tts") };
            var gpu = new GpuManager(clients, budgetMb: 12000, sizes: Sizes);
            var drawing = Aio.Spawn(() => gpu.Ensure("image"));
            await v.Clock.Sleep(0);
            await gpu.Ensure("tts");
            gate.Set();
            await drawing;
            return (log, gpu.Resident.ToList());
        });
        Assert.DoesNotContain("unload image", log);
        Assert.Equal(["image", "tts"], resident);
    }
}
