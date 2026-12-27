import { afterEach, describe, expect, it, vi } from 'vitest';
import { pair, type PairCtrl, type PairPlan, type PairPuck } from './pair.svelte';
import { PAIR_OP, ser16 } from '$lib/protocol/hid';

vi.mock('$lib/state/device.svelte', () => ({ device: { connected: false } }));
vi.mock('$lib/state/fwup.svelte', () => ({ fwup: {} }));

function fixture() {
	const writes: number[] = [];
	const mock = (serial: string) => {
		let reply: DataView;
		return {
			opened: true,
			async sendFeatureReport(id: number, data: Uint8Array) {
				const op = data[0];
				let out: number[] = [];
				if (op === PAIR_OP.identity) out = [1, ...ser16(serial)];
				else if (op === PAIR_OP.readSlot) out = new Array(24).fill(0);
				else if (op === PAIR_OP.readSetting) {
					if (data[2] === 'u'.charCodeAt(0)) out = [2];
				} else writes.push(op); // simulate devices dropping writes
				reply = new DataView(new Uint8Array([id, op, out.length, ...out]).buffer);
			},
			async receiveFeatureReport() {
				return reply;
			},
		} as unknown as HIDDevice;
	};
	const pk: PairPuck = {
		id: 1,
		serial: 'PUCK',
		kind: 'OpenPuck',
		linked: [],
		ifaces: [{ dev: mock('PUCK'), rec: null }],
	};
	const c: PairCtrl = {
		id: 2,
		serial: 'PAD',
		dev: mock('PAD'),
		via: null,
		slots: [null, null],
		active: 0,
		freshReboot: 0,
		readFail: false,
	};
	const plan: PairPlan = {
		pk,
		c,
		slot: 0,
		cslot: 1,
		cname: 'PAD',
		pname: 'PUCK',
		key: new Array(8).fill(5),
		wireless: false,
	};
	return { pk, c, plan, writes };
}

afterEach(() => {
	vi.restoreAllMocks();
});

describe('pairing verification', () => {
	it('leaves the controller untouched on failed receiver readback and keeps the error after refresh', async () => {
		const { plan, writes } = fixture();
		vi.spyOn(pair, 'refreshAll').mockImplementation(async () => {
			pair.statusText = '';
		});
		await pair.doPair(plan);
		expect(writes).toEqual([PAIR_OP.writeSlot]);
		expect(pair.statusText).toMatch(/Pairing failed.*Controller unchanged/);
		expect(pair.busy).toBe(false);
	});

	it('refuses to overwrite a changed controller before stage or commit', async () => {
		const { c, writes } = fixture();
		c.slots[0] = [...new Array(8).fill(7), ...ser16('Original')];
		vi.spyOn(pair, 'ctrlById').mockReturnValue(c);
		await pair.swapCtrlSlots(c.id, 0);
		expect(writes).toEqual([]);
		expect(pair.statusText).toMatch(/changed or unreadable/);
	});

	it('recognizes renamed pairings and the active radio path', () => {
		const { pk, c, plan } = fixture();
		pk.ifaces[0].rec = [...plan.key, ...ser16('Remote')];
		c.slots[1] = [...plan.key, ...ser16('Living room')];
		expect(pair.alreadyPaired(pk, c)).toBe(true);
		c.slots[1] = null;
		expect(pair.alreadyPaired(pk, c)).toBe(false);
		c.via = { puckId: pk.id, slot: 0 };
		expect(pair.alreadyPaired(pk, c)).toBe(true);
	});
});
