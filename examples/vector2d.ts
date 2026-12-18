// TypeScript example: interface, class, arrow function, typed array
interface Metrics {
    width: number;
    height: number;
}

class Box {
    w: number;
    h: number;

    constructor(w: number, h: number) {
        this.w = w;
        this.h = h;
    }

    area(): number {
        return this.w * this.h;
    }
}

const doubleVal = (x: number): number => x * 2;

export function main(): number {
    const box = new Box(5, 6);
    const nums: number[] = [2, 4, 6, 8];
    let sum: number = 0;
    for (let i: number = 0; i < nums.length; i++) {
        sum += nums[i];
    }
    // area(30) + doubleVal(sum=20 -> 40) = 70
    const result = box.area() + doubleVal(sum);
    console.log(result);
    return result;
}
