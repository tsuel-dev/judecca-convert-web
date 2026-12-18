// JavaScript Canvas 2D telemetry bar chart (compiles to WASM .jjs or SDL2 .jds!)
function drawChart(ox, oy) {
    ctx.clearRect(0, 0, 800, 600);
    let peak = 0;
    for (let i = 0; i < 6; i++) {
        let h = 40 + i * 25;
        peak = Math.max(peak, h);
        ctx.fillStyle = "#38bdf8";
        ctx.fillRect(ox + i * 52, oy + 220 - h, 36, h);
    }
    return peak;
}

function main() {
    let peak = drawChart(80, 100);
    console.log(peak);
    return peak;
}
