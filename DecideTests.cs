using Cinder.Core;
using Cinder.Fakes;

namespace Cinder.Tests;

public class DecideTests
{
    [Fact]
    public void Yes_and_no()
    {
        var v = new Vloop();
        var d = new Decider(new FakeLLM([Llm.Say("YES"), Llm.Say("no.")]), v.Platform);
        Assert.True(v.Run(() => d.ShouldSpeak(1, "mia: anyone know a good game")));
        Assert.False(v.Run(() => d.ShouldSpeak(1, "mia: brb")));
    }

    [Fact]
    public void Cooldown()
    {
        var v = new Vloop();
        var clock = new ManualClock();
        var llm = new FakeLLM([Llm.Say("YES"), Llm.Say("YES")]);
        var d = new Decider(llm, v.Platform, cooldown: 30, clock: clock);
        d.MarkSpoke(1);
        Assert.False(v.Run(() => d.ShouldSpeak(1, "hi")));
        Assert.Empty(llm.Calls);
        clock.Now += 31;
        Assert.True(v.Run(() => d.ShouldSpeak(1, "hi")));
    }

    [Fact]
    public void Other_channel()
    {
        var v = new Vloop();
        var d = new Decider(new FakeLLM([Llm.Say("YES")]), v.Platform, cooldown: 30);
        d.MarkSpoke(1);
        Assert.True(v.Run(() => d.ShouldSpeak(2, "hi")));
    }

    [Fact]
    public void Llm_error()
    {
        var v = new Vloop();
        var d = new Decider(new FakeLLM([new RuntimeError("x")]), v.Platform);
        Assert.False(v.Run(() => d.ShouldSpeak(1, "hi")));
    }

    [Fact]
    public void Check_is_cheap()
    {
        var v = new Vloop();
        var llm = new FakeLLM([Llm.Say("NO")]);
        v.Run(() => new Decider(llm, v.Platform).ShouldSpeak(1, "hi"));
        Assert.True(llm.Calls[0].Think == false && llm.Calls[0].Tools == null);
    }
}
