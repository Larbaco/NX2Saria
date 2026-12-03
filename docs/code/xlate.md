# tools/xlate

The shader translator `nx2navi_xlate`: the vendored Ryujinx shader translator 1.3.2 (`tools/vendor/ryujinx`, never
edited) plus the patches of `tools/xlate/patches/`, and the front end of `tools/xlate/`. `tools/build_xlate.py` applies
the patches to a copy of the vendor tree, builds the tool with them and writes the translator's identity
([tools.md](tools.md)); `runtime/gfx/gfx_shader.c` sends it one job per shader and reads the SPIR-V and `res.json` it
writes. What Maxwell does and what the Vulkan path must match: [maxwell.md](../maxwell.md).

The patches are the translator's own changes to the vendored code; the page lists them by file name, in the order they
are applied, with the C# function they add or change as the heading. A patch's notes hold for the code it adds; the
vendored code around it keeps its own comments and is not described here. The identity hashes the patched tree and the
sources of `tools/xlate/` without their comments, so a note changed here or in the code leaves every shader cache key
as it was.

## `tools/xlate/nx2navi_xlate.csproj`

The project of the tool. `RyuSrc` is where it reads the translator's sources: `tools/build_xlate.py` passes the
patched copy under `build/xlate/ryujinx`; without it the project reads `tools/vendor/ryujinx` unpatched. The file
starts with the licence notice of the tool's code, which stays in it.

## `tools/xlate/Program.cs`

The front end of the translator. It starts with the licence notice of the tool's code, which stays in the file.

SPIR-V for Vulkan is the only output: there is no MSL output, no vertex-counter lowering and no near-is-minus-w
rewrite. Depth clip control is reported as supported and non-constant texture offsets as unsupported.

Stdout carries replies only; diagnostics go to stderr. The ways to run it:

```
nx2navi_xlate --serve              one request per stdin line: {"job": {...}, "out": "<dir>"}; one reply line
                                   per request: "ok <key>" or "fail <key> <message>"; a malformed line gets
                                   "fail ? <message>" and the loop continues
nx2navi_xlate <jobs.json> <outdir> batch mode: a JSON array of jobs, prints a summary, exit 1 if any failed
nx2navi_xlate --lower <file>       lowers SM86 instructions given as hex words and prints the Maxwell words
                                   (LowerFile)
```

A job is a JSON object:

| Field | Meaning |
|---|---|
| `key` | the name of the output files |
| `stage` | `vs`, `ps` or `cs`; `ts` or `ms` for an NVN2 task or mesh program (`AmpereLowering.MeshInfo`) |
| `code` | the path of the code: graphics is the 0x50-byte SPH followed by the instructions, compute is the instructions |
| `c1` | the c1 constants as hex |
| `sm86`, `size` | `sm86` true: an NVN2 program of `size` bytes, lowered by `AmpereLowering.cs` |
| `nvn2_table` | `[start, textures, images]`, the binding table of an NVN2 compute program |
| `lowered_out` | a path that receives the lowered Maxwell code |
| `mesh` | `{"stage": 6\|7, "threads", "maxv", "maxp", "topo", "payload", "task"}`, for stage `ts` or `ms` |
| `tex`, `img` | `{slot: type}` and `{slot: {type, fmt}}` |
| `attr`, `fout` | `{loc: float\|sint\|uint}` and `{idx: float\|sint\|uint}` |
| `local`, `shared` | `[x, y, z]` and bytes |
| `debug`, `reduced`, `softfloat64`, `zero_locals` | booleans |
| `sbuf_align`, `subgroup` | integers |

The output is `<out>/<key>.spv` and `<out>/<key>.res.json` (bindings, queried slots, notes).

### `Accessor`

The host side the translator asks (`IGpuAccessor`). `TexBase` and `SampBase` are the byte base of the NVN separate
texture and sampler handles in c[2], 8 bytes per slot; the values come from a full measurement of the Maxwell
references.

`Log()`: the translator's own warnings (a global memory access it could not map to a storage buffer, an invalid
sampler type, ...) go to the `notes` of `res.json` with ours; `IGpuAccessor`'s default dropped them.

The c1 constant segment is the 0x100 bytes before the control segment in the shader package. The jump table of the
indirect jump BRX lives there (`LDC c[1]`); without it the translator cannot resolve the jump targets and the control
flow goes wrong (the particle shaders looped forever). `ConstantBuffer1Read()` reads from it.

`CreateConstantBufferBinding()`: all resources go into set 0, each with a distinct binding number (spirv-cross emits
them as one argument buffer); the translator's convention of giving the buffer of constant segment `index` the binding
`index + 1` is not relied on.

`PoolArray()`: a pool array (bindless) takes one binding number. The runtime moves it to its own set
(`runtime/vk/vk_pipeline.c` `spirv_pool_rebind()`), and 32768 skipped numbers pushed the bindings after it past the
runtime's 16-bit field.

`TexturePoolLength`, `SamplerPoolLength`: bindless handles loaded from memory index the whole texture and sampler pools
(the translator's `BindlessElimination` `GenerateBindlessAccess`): arrays of `TexturePoolLength` textures (handle bits
0-19) and `SamplerPoolLength` samplers (bits 20-31; NVN sampler ids are below 4096). `res.json` marks them `"pool": 1`
(textures) and `2` (samplers); the runtime binds them from its global pool set (`runtime/vk/vk_exec_draw.c`, the texture
and sampler pools). `TexturePoolLength` is the runtime's `VK_POOL_TEX` (`runtime/vk/vk.h`), past Ocarina's pool of 33068
descriptors.

`QuerySamplerType()`: a depth-format texture has the same sampler type here; the host binds a depth view.

`ImgSlot()`: image handles are NVN1 c[2] 0x120 + 8 * slot (NVN2 compute handles are renumbered there by
`AmpereLowering.cs` `Handle()`). `TexSlot()` knows only the separate texture range, so image formats were never
answered: an R32UI view of an R11G11B10F target was declared float, and the raw words the shader packs were converted on
store.

`QueryComputeLocalMemorySize()`: `local_mem` is the local memory bytes of a compute program (the lowering's spill area
adds to it); without it the translator's 0x1000 holds.

`QueryComputeSharedMemorySize()`: the sum of the paired PC shader's groupshared declarations.

`QueryGraphicsState()`: Vulkan's `VK_EXT_depth_clip_control` handles NEAR_IS_MINUS_W, so the shader is never rewritten
(`depth_minus_w` in a job is ignored). `early_fragment_tests` is the fragment shader's NVN control byte +0x718 (the
driver's early-Z-force, the translator's `EarlyZForce`); the SPIR-V then declares `EarlyFragmentTests`. The state is
built with no Y flip and the origin upper-left.

`QueryHostSupportsNonConstantTextureOffset()`: the `ConstOffset` and `ConstOffsets` image operands the translator emits
must be constants in Vulkan. A TLD4.PTP whose offsets come from registers (agl_technique_pfx compute `b940aa86`,
`dfe7662f`) otherwise becomes an `OpConstantComposite` over computed ids, which spirv-val rejects; answering false makes
`TexturePass` emulate only the non-constant offsets.

`QueryHostSupportsShaderFloat64()`: `softfloat64` true lowers the FP64 operations to FP32 (the translator's
`DoubleToFloat` pass), for a host without `shaderFloat64`.

`QueryHostSupportsBufferDeviceAddress()`: the runtime binds the device address table (`runtime/vk/vk_gpa.c`) when the
device has buffer device addresses; global accesses the translator finds no storage buffer for go through it
(patch 0030).

`QueryHostGatherBiasPrecision()`: the sub-texel precision bits of a host whose gathers round differently from Maxwell
(AMD, Intel); the translator then biases the gather coordinates so the same texels are picked
(`TexturePass.InsertCoordGatherBias`). 0 means no bias.

`QueryHostReducedPrecision()`: job `reduced` true relaxes the precision: the translator marks `NoContraction` only on
the operations that must be exact. The default marks all of them, which keeps the bit-exact results of Maxwell's
separate rounding, at the cost of many optimisation-disabled `spvFMul` and the like in the MSL.

`QueryHasUnalignedStorageBuffer()`, `QueryHostStorageBufferOffsetAlignment()`: the host answers for GPUs other than the
RX 9070 (`runtime/vk/vk_caps.c`); absent from the job they keep the translator's defaults. `sbuf_align` n: the host binds
each storage buffer at its guest address rounded down to n (`minStorageBufferOffsetAlignment` above 4), so storage
offsets count from there (the translator's unaligned path; the multi-target path uses n too).

`QueryHostSubgroupSize()`: `subgroup` n is the lanes per subgroup when the host cannot pin 32 (AMD GCN and Vega run 64):
ballots and votes span n lanes.

`QueryMotionPrevious()`: `mvprev` true: the vertex shader also writes last frame's position, computed from the slots
bank + 15 in place of the user banks c3-c16 (patch 0015, `runtime/vk/vk_mvprev.c`). `res.json`'s `mvprev` names the
output location (-1: none) and `mvprev_banks` the banks the position depends on (bit n: cn).

`QueryZeroLocals()`: `zero_locals` true: function-local variables start at 0 (patch 0016; `runtime/vk/vk_caps.c`
decides per driver).

### `Translate()`

Also called by the service mode (`Service.cs`).

`sm86` true: the code is an NVN2 (Switch 2) program as stored, `size` bytes long (control section +0x38); it is lowered
to Maxwell first (`AmpereLowering.cs`). `lowered_out` is a path that receives the Maxwell code.

A task or mesh program is lowered and translated as a compute program whose shared memory holds the stage buffer, then
rewritten into a TaskEXT or MeshEXT module (`MeshSpirv.cs`). The payload size comes from the control section:

- The size field counts 256-byte units, and some task programs and the mesh programs they feed carry 0 there while the
  payload is used (the task writes the mesh count at +4, the mesh reads ISBERD region 7 at 0x10 and 0x14): a payload
  under 256 bytes rounds down. One unit covers it.
- The size field counts the program's own data, which starts after the buffer's header (the mesh count at +4, the words
  at 0x10 and 0x14): an Ocarina foliage task with a size of 3072 writes three 1024-byte arrays from 0x18, up to byte
  3096. A payload cut at 3072 bytes lost the last entries of the third array, and its mesh programs read past the end of
  their buffer there, a different value on every run: a few leaves of each dense patch moved between the depth pre-pass
  and the colour pass and left white specks. The header comes on top, rounded to 16 bytes.

A compute program's own local memory is `local_mem` from its control section, at least the translator's default of
0x1000 bytes; the lowering's spill area goes after it.

Job `debug` false turns DebugMode off: DebugMode skips the AST optimiser and the output is full of temporaries; the
semantics are unchanged.

`glsl_out` is a path that receives the same program as GLSL, for reading (diagnosis only).

A recursive call graph (subroutines the translator could not tell apart) is refused: Vulkan forbids it and NVIDIA's
compiler overflows its stack on it (`tools/xlate/MeshSpirv.cs` `CallCycle()`).

A buffer whose address is a pointer stored in another storage buffer (patch 0022, `GlobalToStorage` `PointerSlotFlag`)
has `cb_slot` 0x20 | the slot of the outer buffer's address, `cb_offset` its word offset in bits 0-9 and the pointer's
byte offset in the outer buffer / 8 in bits 10-15. It is written as the outer buffer's `cb_slot` and `cb_offset` plus
`ptr`, the byte offset. A buffer with `cb_slot` 0x40 is the device address table (patch 0030,
`ResourceManager.DeviceAddressTableCbSlot`) and gets `"table": true`.

### `LowerFile()`

`--lower <file>` runs `AmpereLowering` on a few SM86 instructions, for executing single instructions on the CPU
(`tests/maxwell_warp_emu.py`). Each line of the file is one instruction as four hex 32-bit words `w0 w1 w2 w3` (w0 = bits
0-31, optional `0x` prefix; blank lines and `#` comments are skipped). They are lowered as a compute program
(`AmpereLowering.Lower` with graphics false), with an SM86 EXIT appended unless the last instruction is an unpredicated
EXIT. It prints the lowered Maxwell instruction words in program order, one 16-digit hex word per line: the scheduling
words `Lower` puts first in every 32 bytes are left out, the closing EXIT `Lower` appends is kept. Then `urbase N` (the
register UR0 maps to, `AmpereLowering.LastUrBase`) and, in spill mode only, `local N` (the local memory bytes the
program needs). Errors go to stderr with exit code 1.

The appended SM86 EXIT is opcode 0x94d under PT (bits 12-15 = 7) with the second condition PT (bits 87-90 = 7)
(`AmpereLowering.cs` `Exit()`). The compute layout is the one of `AmpereLowering.Lower`: a scheduling word at every
32-byte boundary, instructions in the other slots, zero padding after the closing EXIT; instruction words are never 0,
so the last nonzero one ends the program.

### `Main()`

Serve mode reads one request per line, `{"job": {...}, "out": "<dir>"}`, and writes one reply line, `ok <key>` or
`fail <key> <message>`.

## `tools/xlate/MeshSpirv.cs`

Turns the compute SPIR-V the translator made from a lowered NVN2 task or mesh program (`AmpereLowering.MeshInfo`) into a
TaskEXT or MeshEXT module (`SPV_EXT_mesh_shader`, `VK_EXT_mesh_shader`).

The translator's main function is kept as it is and called from a new entry function:

```
mesh: [after a task stage: the task payload copied into the shared memory payload area, barrier] main; barrier;
      SetMeshOutputsEXT(vertex limit, primitive count from shared memory); every thread copies vertices
      i, i + threads, ... and primitives likewise from the shared memory stage buffer into the outputs: position
      and point size built-ins, generic vector g at location g, the primitive's vertex indices
task: main; barrier; the payload area copied out to the TaskPayloadWorkgroupEXT variable; EmitMeshTasksEXT with
      the mesh workgroup count the program wrote
```

An EXIT in main returns to the entry function, so threads that leave early still reach the barrier.
`SPV_EXT_mesh_shader` needs SPIR-V 1.4, where BufferBlock is gone: the translator's storage buffers (Uniform +
BufferBlock, SPIR-V 1.3) move to the StorageBuffer storage class with Block, and the entry point lists every global
variable. Opcode and enum numbers are the SPIR-V 1.6 specification's and `SPV_EXT_mesh_shader`'s.

### `GenericLocations()`

The generic vectors the mesh program writes (output locations).

### `Insn`

`W` holds the operands, without the opcode word.

### `CallCycle()`

The first function that reaches itself through `OpFunctionCall`, or -1. Vulkan SPIR-V forbids recursion
(`VUID-StandaloneSpirv-None-04634`); NVIDIA's compiler inlines such a cycle until its thread's stack overflows. The
state map holds 1 for a function on the path and 2 for one that is done.

### `Convert()`

The steps, in the order of the code:

1. Storage buffers: Uniform + BufferBlock become StorageBuffer + Block. `pointee` maps a pointer type to its storage
   class and pointee, `newTypes` and `globals` (new types, constants, variables) are inserted before the first function,
   `sbPointerOf` maps a pointee to its StorageBuffer pointer type, and `preamble` (capability, extension, import) goes
   after the last capability.
2. The entry function body. `Barrier()` is a Workgroup, Workgroup, AcquireRelease | WorkgroupMemory control barrier.
   `If()` is `if (a < b) { then() }`. `CopyPayload()` copies words i, i + threads, ... below the payload's word count
   between the shared memory from word `sharedAt` and the payload variable. `ZeroShared()` sets the shared memory words
   [0, n) to 0, word i by thread i mod threads, in a loop, as a large stage buffer would otherwise unroll into hundreds
   of stores; `from` is the label of the block the loop is entered from, and the merge instruction comes right before
   the block's branch.
3. A task stage: the mesh count starts at 0. A task that culls everything never writes it, and the word then held what
   the workgroup's shared memory last had, up to tens of thousands of mesh groups and a lost device. The count is
   limited to one mesh group per task thread at most: a garbage count cannot launch more than the task could fill.
4. A mesh stage: the whole stage buffer below the payload starts at 0 (the vertex lines, the primitive count and the
   vertex indices). Vulkan leaves workgroup memory undefined, and a mesh program need not write every vertex it has room
   for, nor every index byte, nor its count when it emits nothing; the copy reads all of them, so whatever an earlier
   workgroup left there became vertices and primitives (on AMD, long thin triangles across the foliage's shadow map).
   Now an unwritten vertex reads as zeros and an unwritten index as vertex 0.
5. Outputs. Vertex output word `((v >> 5) * lines + line) * 32 + (v & 31)` of the vertex area; the layer and viewport
   index are per primitive in Vulkan and are not written; a component of an output vector that the program's output map
   leaves out reads as Maxwell gives an unwritten one, (0, 0, 0, 1), instead of whatever the output held. The primitive
   indices are at byte `4 + ipp * p + j` of the primitive area.
6. Reassembly. The entry point gets the new execution model and function, and every global variable as its interface
   (SPIR-V 1.4).

## `tools/xlate/AmpereLowering.cs`

Switch 2 (NVN2) shader programs are SM86 (Ampere) code; the shader translator decodes Maxwell (SM5x) only. This file
rewrites each SM86 instruction as one or more Maxwell instructions with the same meaning, so the translator's Maxwell
decoder, IR and SPIR-V backend run unchanged. Instructions this file does not know make the whole program fail with the
opcode and the reason, so coverage grows by census: run the census over a directory of shader dumps (`NX2NAVI_SHADER_DUMP`,
`runtime/nvn/nvn_api_obj.c`; `tools/shader_census.py` reads the packages).

Encoding facts: the SM70+ instruction field layouts; the Maxwell side is the translator's `Decoders/InstTable.cs` and
`InstDecoders.cs`. Where SM86 and the translator's Maxwell model differ: MUFU.SIN and MUFU.COS take turns, BSSY and BSYNC
are reconvergence hints, bank 24 is never bound.

**Layout.** Graphics programs keep the first 0x50 bytes of the 0x80-byte Turing+ header (the same fields as Maxwell's
header), then the instructions; Maxwell puts a scheduling word first in every 32 bytes counted from the first
instruction (the translator's `Decoder` skips them), written as 0. Compute programs start at address 0.

**Registers.** Guest registers keep their numbers. Uniform registers live just above the highest register the program
uses (`UrBase`, even so pairs stay aligned; URZ is RZ) and must end below R239. R239-R254 are this file's scratch
registers; R237 and R238 hold the uniform predicate state (see "Uniform predicates" below). A program that leaves no
room for them (task and mesh programs use up to R252) is lowered again in spill mode: guest registers from `SpillFrom`
up live in local memory after the program's own, and an instruction that names one works on a block of four
temporaries (R188-R203, one block per aligned group of four guest registers, so pairs and quads stay contiguous) loaded
before it and stored after it; uniform registers then take blocks of four from R204-R235 (eight groups: an Ocarina mesh
program used more than the four R220-R235 held). A program with more than eight groups of uniform registers is lowered
once more in the wide spill layout: guest registers from R156 spilled, temporaries R156-R171, uniform registers
R172-R235 (sixteen groups, UR0-UR62). Programs that fit keep the first layout.

**Uniform predicates.** UPk is bit k of `RUP`. An instruction that reads or writes uniform predicates runs with UPk
swapped into Pk: the guest's Pk saved to `USAVE` (P2R), UPk loaded (R2P), the instruction lowered as if its predicate
fields named P registers, written UPs merged back into `RUP` (P2R), the guest's P restored (R2P).

**Scratch** (`SA`, `SB`, `SC`, `SX`, `TexCoord`, `TexMeta`, `TexOut`): operand A/B/C materialisation, a spare, texture
coordinates, texture meta values, texture results.

`C1` is the program's c1 constants (NVN2: after the code; BRX jump tables), or null; the caller sets it before `Lower()`.
`LastUrBase` is for diagnostics only (`tools/xlate/Program.cs` `LowerFile()`, the `--lower` mode): the register UR0 was
mapped to by the last `Lowerer` built on this thread (`Lowerer.UrBase`; `SpillFrom` in spill mode). Lowering never reads
it.

### `RegisterPressureException`

The registers do not fit the plain layout: `Lower()` retries in spill mode.

### `UrPoolException`

The uniform registers do not fit the spill layout's pool: `Lower()` retries in the wide spill layout.

### `SpillLayout`

The spill layouts: guest registers from `SpillFrom` up in local memory, the temporaries from there, the uniform pool
after them up to `UrPoolEnd`.

### `MeshInfo`

Task (NVN2 stage 6) and mesh (stage 7) programs. Both are lowered as compute programs: the stage buffer they write with
ISBEWR and read with ISBERD becomes shared memory, laid out by this record, and `MeshSpirv.cs` turns the compute SPIR-V
into a TaskEXT or MeshEXT entry point that hands the buffer to Vulkan.

```
Mesh: vertex outputs at Attr: 32-vertex groups, a 32-word line per output component, word
      ((v >> 5) * Lines + line) * 32 + (v & 31); the primitive count at Map + 0 (ISBEWR region 1) and the
      primitive's vertex indices as bytes from Map + 4 (region 0); the task payload at Pay (ISBERD region 7).
Task: the payload at Pay: the mesh workgroup count at Pay + 4, the data from Pay + 0x10 (region 7).
```

ISBERD of address 0 in region 15 (no task) or 7 reads the workgroup's index. The control section fields
(`runtime/gfx/gfx_shader.c` `build_request()`): +0x58 low 16 bits the workgroup size, bits 24-31 the payload size in 256
bytes; +0x5c byte 3 the primitive type (1 points, 2 lines, 3 triangles), byte 2 set when a task stage feeds the mesh
stage; +0x60 low 16 bits the vertex limit, high 16 bits the primitive limit.

`Lines` lists the output lines in order: the Maxwell attribute address of each component (0x60.. system values,
0x80 + 16g + 4c for generic g component c).

### `Layout()`

The lines come from the output map of the program header (the Turing+ VTG header, the same bytes as Maxwell's): system
values B at byte 0x35, attributes 0x60-0x7c one bit each; generic vectors from byte 0x36, a nibble each, component x in
bit 0. System values A (0x34) and C (0x48) are not expected in mesh programs.

### `Lowerer`

`_guard` is the SM86 instruction's predicate, in Maxwell position (bits 16-19). `_header` is the program header, null for
compute. `UrBase`: R(UrBase + n) holds URn; guest registers are below it. `_table` is the NVN2 compute binding table
(start byte, texture entries, image entries), or null. `_mesh` is the task or mesh program (lowered as compute), else
null. In spill mode: `_spillAt` is the byte offset of guest register `SpillFrom` in local memory (-1 otherwise), `_sl` the
layout, `_temps` maps a guest register group (r & ~3) to its temporaries for this instruction, and `_urBlocks` maps a
uniform register group (n & ~3) to its registers.

`_uniform`: while a uniform-datapath instruction is lowered through its vector twin (`UniformAlu()`), register fields
name uniform registers.

### `Spilled()`, `SpillStore()`

Spill mode: `Spilled()` gives the temporary that holds guest register r for this instruction, loading its group on first
use (LDL.32 into t+k from `[RZ + slot]`); `SpillStore()` writes the temporaries of this instruction back to local memory
(STL.32).

### `HighestGpr()`

The highest general register the program names (destination, A, B in the register form, C), counting the register
fields of uniform-datapath instructions too: an overestimate only moves the uniform registers up. Opcode bases 0x140-0x15f
(branches, calls, exits, barriers) have no register fields.

Register ranges the base fields do not show: LDSM writes Rd..Rd+count-1; TXD reads Ra..Ra+2 and Rb..Rb+3 and writes the
second destination pair; HMMA reads A (K/4 registers), B (K/8) and C and writes D, where C and D are a pair (.F16) or
four registers (.F32, bit 76). 64- and 128-bit loads write Rd..Rd+1 or Rd..Rd+3, the stores read Rb..Rb+1 or Rb..Rb+3
(size 73-75: 5, 6); a program that names only Rd of its highest quad would otherwise put UR0 and UR1 in its top
registers. Also counted: the new value of ATOMG.CAS (bits 64-71), the data of SUATOM and the sample index of TLD.MS
(bits 32-39), the C of ALU forms (opcode base below 0x080) and the second destinations of TEX (0x160-0x16f).

### `EmitG()`, `Put()`

`EmitG()` guards the word by the instruction's own predicate. `Put()`: guarded means under the instruction's predicate (a
guest-visible write); otherwise the write is unconditional (scratch).

### `Sel()`, `IsetpLtU()`

`Sel()`: Rd = p ? a : b (p: index | negate << 3). `IsetpLtU()`: Pd = a < b, unsigned (the carry out of a + b is sum < a).

### `Bank()`

Constant bank 24 holds NVN2 driver data the shaders read (fullscreen passes: texel size, viewport rectangle); Maxwell has
18 banks, so it is bank 17 here and the runtime binds it there.

### `Cbuf()`

The constant-buffer operand: byte offset 38-53, bank 54-58.

### `Raw()`

Source 0 (A), 1 (B) or 2 (C) with its float modifiers. The forms (bits 9-11): 1 B and C registers, 2 C immediate, 3 C
constant, 4 B immediate, 5 B constant, 6 B uniform, 7 C uniform. A wide (immediate, constant or uniform) operand uses
bits 32-63; the register operand that would sit there then moves to bits 64-71. `SecondSlot`: the second operand of a
two-source instruction sits in the B slot, or in the C slot for forms 2, 3 and 7.

### `Mat()`

Applies the float abs and neg in a scratch register, with bit operations, so -0.0 and NaN payloads stay exact.

### `RequireUniformGuardTrue()`

A uniform guard is swapped in by `Run()` like any other uniform predicate operand.

### `IsUniformOp()`

The uniform-datapath instructions: their guard and predicate fields name uniform predicates. VOTEU (0x9c3) is the one
outside the base range 0x080-0x0bf (0x886 inside it is not uniform).

### `UniformPredicates()`

The uniform predicates the instruction reads and writes, as masks of UP indices (UPT excluded). The opcode bases it
reads: UISETP 0x08c, UPLOP3 0x09c, UIADD3 0x090, ULOP3 0x092, USEL 0x087.

### `Run()`

The driver. The uniform predicates start false (`RUP` is 0). A `@!PT` instruction never runs: it is compiler padding. The
P2R and R2P words around an instruction that touches uniform predicates are the swap of "Uniform predicates" above:
P2R saves the guest P, R2P loads the UPs, a P2R merges the written ones back, R2P restores.

### `LowerOne()`

The opcodes that lower to nothing are scheduling, dependency and reconvergence hints: the translator runs each thread on
its own. They are NOP 0x918, DEPBAR 0x91a, BSSY 0x945, BSYNC 0x941, BREAK 0x942, WARPSYNC 0x948 and ERRBAR 0x9ab (it waits
for earlier memory errors to be reported, which the host GPU does not do here).

The opcodes that go to `UniformAlu()`: UIADD3 0x290, 0x890, 0xa90; UIMAD and UIMAD.WIDE 0x2a4, 0x4a4, 0x8a4, 0xaa4, 0x2a5,
0x8a5; ULOP3 0x292, 0x892, 0xa92; USHF 0x299, 0x499, 0x899; ULEA 0x291, 0x891; USEL 0x287, 0x887; UISETP 0x28c, 0x88c,
0xa8c; UPLOP3 0x89c; UPRMT 0x296, 0x896. The half-precision ones that go to `Half()`: HADD2 0x230, 0x430, 0x630; HMUL2 0x232,
0x832, 0xa32; HFMA2 0x231, 0x431, 0x631, 0x831, 0xa31.

### `Uldc()`

ULDC: width (bits 73-75) 4 = 32 bit, 5 = 64 bit into a uniform pair. The widths below 4 (U8, S8, U16, S16) are a Maxwell
LDC with the same width code and an immediate address (any alignment). This form, 0xab9, has no register index: bits
24-29 are not read, as for the 32- and 64-bit loads; compilers leave 0 there as well as 63, and the 0 cases failed.
0xabb is the indexed form (`UldcIndexed()`).

### `UniformAlu()`

Uniform-datapath arithmetic (UIADD3, UIMAD, UIMAD.WIDE, ULOP3, USHF, ULEA, USEL) has the encoding of its vector twin (base
opcode - 0x80) with uniform registers in the register fields and bit 91 set; it is lowered as the twin with the fields
read as uniform registers; its predicate fields name uniform predicates, which `Run()` has swapped into the P registers
of the same numbers. Bit 91 is cleared before the twin is lowered.

### `Fmul()`

FMUL scale (bits 84-86): 1-3 divide by 8, 4, 2; 4 none; 5-7 multiply by 2, 4, 8. Maxwell's scale field is 0 none, 1-3
divide by 2, 4, 8, 4-6 multiply by 8, 4, 2 (`FmulScale`).

### `Fmnmx()`

FMNMX: Rd = p ? min : max (p in bits 87-90). `.NAN` (bit 81) is not lowered.

### `Mufu()`

MUFU: operation in bits 74-79, numbered as Maxwell's (0 COS, 1 SIN, 2 EX2, 3 LG2, 4 RCP, 5 RSQ, 8 SQRT). SM70+ COS and SIN
take the angle in turns (the compiler multiplies by 1/2pi first); the translator's take radians, so the lowering
multiplies by 2pi (0x40c90fdb) first.

MUFU.F16 (bit 73, register form): the half in the low or, with bit 60, the high 16 bits of Rb, abs 62 and neg 63; the
result is a half in the low 16 bits. The upscaler's colour decode raises halves to a power this way (LG2.F16, HMUL2,
EX2.F16, the two lanes packed by PRMT). It is lowered as F2F to F32, the F32 function and F2F back to F16 (round to
nearest), which writes the half with the high 16 bits clear.

### `Frnd()`

FRND.F32: the rounding (bits 78-79: nearest, floor, ceil, trunc) as Maxwell F2F.F32.F32 with integer rounding.

### `Setp()`

FSETP and ISETP: P (bits 81-83), Q (84-86), combined with Pc (87-90) by the operation in 74-75.

### `Fset()`

FSET.BF: Rd = 1.0 or 0.0.

### `Sel_()`

SEL and FSEL: Rd = p ? a : b (p in bits 87-90). FSEL applies the float modifiers first.

### `I2fp()`

I2FP.F32.{U32,S32}: bit 74 signed, rounding in 78-79.

### `Iadd3_()`

IADD3 Rd, [Pu,] a, b, c. Negations are arithmetic (Maxwell IADD3's too). One carry out (bits 81-83) with c = RZ, or `.X`
(bit 74) adding the carry-in predicate of bits 87-90. The sum is 34 bits: the low word in R244 and the carry count in R245
(IADD.CC, then IADD.X). A negated source is ~x, plus 1 unless `.X`, whose carry-ins (bits 87-90 and 77-80) are added
instead. Pu is bit 32, Pv bit 33. An output that is the guard is written last.

### `Imad()`

IMAD Rd, a, b, c (low word); bit 73 signed, bit 75 negates c (~c with `.X`), `.X` (bit 74) adds the carry-in predicate of
bits 87-90 (with `.X` the +1 of the negation comes as the carry). A carry out (bits 81-83) is not lowered; `.HI` and `.WIDE`
are `ImadWide()`.

### `ImadWide()`

IMAD.HI Rd and IMAD.WIDE Rd:Rd+1 = a * b + (c+1:c), bit 73 signed. b is a register (bits 32-39), an immediate (0x8xx) or a
constant (0xa27); 0x625 takes b from bits 64-71 and adds a constant pair. The 64-bit sum uses Maxwell IMUL.LO and IMUL.HI
and IADD.CC and IADD.X into R247:R248. A carry out (bits 81-83) is not lowered.

### `Iabs()`

IABS Rd, b: max(b, -b), signed.

### `Lop3()`

LOP3.LUT: the table in bits 72-79, optional P = result != 0 (bits 81-83).

### `Imnmx()`

IMNMX: Rd = p ? min : max (p in bits 87-90), bit 73 signed.

### `Shf()`

SHF Rd, low (A), shift (B), high (C): bits 73-74 type (0 S64, 1 U64, 2 S32, 3 U32), 75 `.W` (wrap), 76 right, 80 `.HI` (the
high word of the 64-bit result). The four cases: the high word of (high:low) << s; the low word, low << s; the low word of
(high:low) >> s; the high word, high >> s.

### `Lea()`

LEA Rd, [Pu,] a, b, s: (a << s) + b, shift in bits 75-79, bit 63 negates b. LEA.HI (bit 80): b + the high word of (c:a) << s
(bit 73 sign-extends a when c is RZ); `.X` (bit 74) adds the carry predicate of bits 87-90. The carry is sum < b.

The sum goes to scratch unconditionally; only the destination and the carry are guarded. A guarded copy of b made a
constant-buffer base (c[0][0x110] in Ocarina's edge-AA tile list, prog 98) a phi of it and the scratch register's old
value, and `GlobalToStorage` could not find the buffer.

With c = RZ the high word is a right shift of a by 32 - s (arithmetic when bit 73 sign-extends a); otherwise it is SHF.L.HI
of (c:a) by s.

### `AttributeAccess()`

ALD and AST: address bits 40-49, components 74-75 (+1), patch 76, output 79; the vertex register is 32 (ALD) or 64 (AST).
a[0x5c] is an Ampere per-primitive hint (shading rate); nothing reads it back.

### `Ipa()`

IPA: attribute (bits 64-71, in words), sample mode 76-77 (default or centroid), bit 78 flat. Like Maxwell's IPA.PASS, SM86
IPA of a perspective input returns the value times 1/w, and the NVN2 compiler multiplies by w itself (IPA a[0x7c],
MUFU.RCP, FMUL). Treating it as perspective-correct and adding IPA.MULTIPLY by w scaled every texture coordinate by w a
second time: Ocarina's floors and walls smeared along the view.

### `Cs2r()`

CS2R Rd, SRZ: a zeroed register pair.

### `Isbewr()`

ISBEWR [Ra + imm], Rb: a stage buffer write of a task or mesh program (`MeshInfo`): Ra 24-31, Rb 32-39, the byte offset
40-63, the region 75-78, bit 79 set (a write). Region 15 is the vertex outputs, 0 the primitive indices (bytes), 1 the
primitive count, 7 the task payload. It becomes a shared memory store.

### `Isberd()`

ISBERD Rd, [Ra + imm]: a stage buffer read (fields as ISBEWR's, bit 79 clear). Address 0 of region 15 (a mesh program
without a task stage, a task program) or of region 7 (a mesh program after a task stage) is the workgroup's index (an S2R
of SR_CTAID.X); region 7 elsewhere is the task payload. With bit 79 set (the output side, as ISBEWR's) a task program reads
back the payload it writes (AglShader's task program stores a word and reloads it).

### `S2r()`

S2R and S2UR: the special register in bits 72-79, numbered as Maxwell's (lane id 0, thread and workgroup ids 33-39, lane
masks 56-60, ...). SR 132 (variable-rate shading: fragment width and height in bytes 1 and 2) reads as 1x1.

### `R2ur()`

R2UR: a uniform register takes the value of the first active lane. Uniform registers are per-thread here, so this is a move
(the compiler emits R2UR for values that are uniform, or loops until they are).

### `Tex()`

TEX (bound): Rd 16-23, Ra 24-31, Rb 32-39, descriptor word offset 40-53, its bank 54-58, dimension 61-63 (1D, 2D, 3D, CUBE,
ARRAY_1D, ARRAY_2D, -, ARRAY_CUBE), second destination 64-71, mask 72-75, offsets 76, depth compare 78, FP16 results 79, LOD
mode 87-89 (numbered as Maxwell's), bit 90 no-dependency. Operands: array index, coordinates, then LOD or bias, offsets, depth
reference; up to four values are split as halves over Ra and Rb (1+1, 2+1, 2+2), five or more as four in Ra and the rest in
Rb. Maxwell TEX takes the coordinates in Ra.. and the rest in Rb.., and writes the masked components to consecutive
registers.

The forms: 0xb60 a bound descriptor; the bindless forms take the 32-bit handle (texture index in bits 0-19, sampler index
above) from a uniform register in bits 40-45 (0xf60) or, with bit 59 (`.B`) set, as one more operand right after the
coordinates (0x361; with bit 60 clear Ra holds all coordinates and Rb the handle and the rest). Bindless becomes Maxwell
TEX.B, the handle first among the meta registers (offsets bit 36, LOD mode 37): the translator then indexes its
texture-pool arrays with it (`BindlessElimination` `GenerateBindlessAccess`, the handle being loaded from memory).

### `Tmml()`

TMML (LOD query; results 8.8 fixed point as Maxwell's), 1D, 2D, 3D, CUBE. 0xb69 a bound descriptor; 0xf69 the handle in a
uniform register (bits 40-45, bit 91 set); 0x36a (TMML.B, bit 59) the handle in Rb and every coordinate in Ra. Coordinates
come from Ra, or from Ra and Rb as TEX's when Rb is a register. Maxwell TMML (0xdf58, descriptor in 36-48) and TMML.B (0xdf60,
handle in Rb), dimension in Maxwell's TexDim numbering.

### `TldBindless()`

TLD.LZ with the handle in a uniform register (0xf66: bits 40-45, bit 91 and bit 60 set): Maxwell TLD.B, the coordinates
x | y, layer, x | y or x, y | z over Ra and Rb (1D, 2D, ARRAY_2D, 3D) and the handle in Rb.

### `TxqBindless()`

TXQ.B (0x370): the handle in Ra and the level in Ra+1, as Maxwell TXQ.B (0xdf50) takes them; query 1 (dimensions), results as
TXQ's.

### `F2i()`

F2I: destination signed (bit 72) and size (75-76: 8, 16, 32 bits), rounding 78-79 (nearest, floor, ceil, trunc), FTZ 80,
source size 84-85 (F16, F32). Maxwell F2I has the same rounding order. Opcode 0x905 is F2I of a 32-bit immediate. The format
word is ISrcDstFmt: U8 0, U16 1, U32 2, plus 4 for signed.

### `Ldc()`

LDC Rd, c[bank][Ra + offset]: offset 38-53, bank 54-58, size 73-75 (as Maxwell's: U8 S8 U16 S16 32 64), mode 78-79 (0, or 2
`.IS`: Ra addresses all banks).

### `GlobalAddress()`

The global memory address of LDG and STG: a 64-bit register pair (Ra, `.E`), or a uniform pair (bits 32-37 for loads,
64-69 for stores) plus Ra (64-bit when bit 90 is set, else zero-extended), or with the `desc[UR][Ra.64]` forms Ra alone (the
uniform pair is a cache-policy descriptor). Sums go to R244:R245 (IADD.CC, IADD.X).

Bit 78 is `.STRONG.GPU` instead of `.STRONG.SM` (two agl_common compute programs load their arguments and store their results
so): the translator's accesses have no scope, which gives the same values outside a race.

### `Ldg()`

LDG Rd, [address + offset]: offset 40-63 (signed), size 73-75 (U8 S8 U16 S16 32 64 128, as Maxwell's).

### `Stg()`

STG [address + offset], Rdata: data 32-39, offset 40-63, size 73-75; `.E` (bit 72) required.

### `Tld()`

TLD (texel fetch, integer coordinates): fields as TEX; LOD mode 87-89 is 1 (`.LZ`) or 3 (`.LL`, the level after the
coordinates), offsets bit 76. Maxwell TLD takes its operands as Maxwell TEX does. Bit 78 (`.MS`) reads one sample of a
multisampled 2D texture, its index in the operand after the coordinates (agl_common's 2x resolve: TLD.LZ.MS with samples 0
and 1, averaged); it is lowered for `.LZ` without offsets only, as Maxwell's MS bit 50.

### `Txq()`

TXQ (dimensions): level in Ra, descriptor offset 40-53 in bank 54-58 (2), mask 72-75, second destination 64-71 for the third
and fourth values. Maxwell TXQ with query 1 (dimension) writes them to consecutive registers.

### `TexResults()`

The texture results: the components of the mask, from `TexOut` on, to Rd, Rd+1 and then the second destination (bits 64-71)
when there is one. FP16 results pack (c0, c1) into the first register and (c2, c3) into the second, the first of each pair
in the low half (F2F.F16 writes its half there; ISCADD merges).

### `Prmt()`

PRMT Rd, a, selector (B slot), c: byte i of the result is byte (s & 7) of c:a, its sign repeated when s & 8; the mode (bits
72-75) other than the default index mode is not lowered. Maxwell PRMT has the same meaning (patch 0021 makes the translator
implement it).

### `Flo()`

FLO Rd, b: the index of the highest set bit (bit 73 signed, bit 74 `.SH`: the shift amount, bit 63 of ~b).

### `Hsetp2()`

HSETP2 P, Q, a, b: compare 76-79, FTZ 80, P and Q 81-86, combined with Pc (87-90) by bits 69-70, H_AND 71; A: reg 24, neg 72,
abs 73, swizzle 74-75; b: a register (swizzle 60-61, abs 62, neg 63) or an immediate half pair. Maxwell HSETP2 has the same
fields at its own positions.

### `PredicateRegister()`

P2R Rd, PR, Ra, mask and R2P PR, Ra, mask: immediate mask (bits 32-38), byte select 76-77, Ra the merge source (P2R) or the
value (R2P), as Maxwell's P2R and R2P with an immediate.

### `Sured()`

SURED.D.op U32 (bound descriptor): data 32-39, coordinates 24-31, operation 87-89 (ADD MIN MAX INC DEC AND OR XOR, as
Maxwell's), dimension 61-63 (1D buffer or 2D), descriptor offset 40-53 in bank 54-58. Maxwell's SURED is 1110101101011 in the
top bits (0xeb58, `InstTable` `Sured`); 0xeb48 matched no instruction, so the translator skipped every SURED: Ocarina's edge
AA (the blend-weight pass ORs its weights into an image) never wrote anything.

### `Suatom()`

SUATOM.D.op U32 (bound descriptor): Rd = the image word's old value, fields as SURED's plus the destination and the result
predicate 81-83 (PT only). agl_technique_pfx's append counters add to word 0 of a 1D image this way. Maxwell's SUATOM.D is
11101010 in the top bits with bit 54 clear (`InstTable` `Suatom`): operation 29-32, dimension 33-35, descriptor 36-48, size
51-53 (U32 0).

### `AtomgCas()`

ATOMG.E.CAS U32: Rd = [Ra.64 + offset 40-63], replaced by Rc (64-71) where it equals Rb (32-39). The foliage compute programs
claim hash slots with it. Maxwell ATOM.E.CAS takes the compare value in Rb and the new value in Rb + 1 (patch 0037, which
also makes the translator emit it), so both go to SB and SB + 1 first. Only a zero offset is lowered.

### `Redux()`

REDUX URd, Ra: Ra reduced over the warp's active lanes into a uniform register. Mode (bits 78-80): SUM 3 (modulo 2^32), MIN 4,
MAX 5 (unsigned, signed with bit 73), OR 1, XOR 2. Lowered as VOTE.ANY (the active-lane mask) and one SHFL.IDX per lane; an
inactive lane contributes the operation's identity. In the code: the signed order is turned into an unsigned one by flipping bit 31 of each lane's value (and back at the end), SHR by
the lane number gives that lane's bit of the ballot, and "0 or ~0" is the mask m made from it by an IADD3 of the negated bit. Each
lane's value x is then combined with m so that an inactive lane contributes the identity: `x | ~m` (LOP3 table 0xF3) for MIN, `x & m`
(table 0xC0) for the other modes.

### `Match()`

MATCH.ALL Pd, Rd, Ra (op 0x3a1 with no mode bits; Ocarina's NVN2 compute programs test `subgroupAllEqual` with it before an
aggregated shared atomic: `@!Pd` per-lane ATOMS, else REDUX and one): Pd = every active lane holds Ra's value, Rd = the
active-lane mask then, else 0. Lowered as VOTE.ANY (the active lanes), FLO (the highest of them), SHFL.IDX (that lane's
value), ISETP.EQ into Pd and VOTE.ALL over Pd. Only the unguarded form with a predicate destination is taken. Bit 73 is
`.U64`: Ra:Ra+1 is compared, the high word ANDed into Pd.

### `AtomsPopcInc()`

ATOMS.POPC.INC RZ, [Ra + URb + offset] (op 0xf8c, mode word 0x0d000000; the increment of Ocarina's aggregated shared counters
after MATCH and REDUX): memory goes up by the number of active lanes. With no result register that is one ATOMS.ADD of 1 per
active lane, which is what this emits; a form that wants the per-lane result (its rank among the active lanes) is not taken.
Bits 78-79 scale Ra as LDS and STS's stride does (`SharedAccess()`): the luminance histograms of agl_common use 3, three
counters in each 16-byte bin at offsets 0, 4 and 8.

### `Vote()`

VOTE Rd, Pu, Pin: a ballot into Rd (URd for VOTEU), mode 72-73 (ALL, ANY, EQ) over the vector predicate of bits 87-90,
result predicate 81-83 (a uniform predicate for VOTEU). Maxwell VOTE has the same fields. VOTEU's output goes through Pk (k
its UP index) with the guest's Pk saved around it; no uniform predicate is read.

### `Atomg()`

ATOMG.E U32: Rd = the atomic op (87-90, numbered as Maxwell ATOM's: ADD MIN MAX INC DEC AND OR XOR EXCH) of [address + offset
40-63] with Rb (32-39); the address is a register pair (24-31) or a uniform pair (64-69).

### `Red()`

RED.E (global reduction, no result): op 87-89 (ADD MIN MAX INC DEC AND OR XOR), type 73-75 (U32, S32, F32 add), data 32-39,
address a register pair (24-31) or, with Ra = RZ, a uniform pair (64-69), offset 40-63.

### `Shfl()`

SHFL Rd, [Pout,] a, lane, mask: the lane an immediate (53-57; 0x989, 0xf89) or a register (32-39), the clamp and segment mask
an immediate (40-52; 0x589, 0xf89) or a register (64-71), mode 58-59 (IDX UP DOWN BFLY), lane-valid predicate 81-83. Maxwell
SHFL has the same choices.

### `Fswzadd()`

FSWZADD Rd, a, b (64-71), per-lane operation codes (bits 32-39): 0 a+b, 1 a-b, 2 b-a, 3 b. Maxwell numbers 1 and 2 the other
way round.

### `Atoms()`

ATOMS (shared) U32 and S32 (bit 73): Rd = op (87-90, as Maxwell ATOMS's) of [Ra + offset 40-63] with Rb.

### `Sgxt()`

SGXT Rd, a, n (immediate): the low n bits of a, sign-extended with bit 73 (else zero-extended): Maxwell BFE from bit 0, n bits.

### `Brev()`

BREV Rd, b (register): Maxwell SHR.BREV by 0.

### `Hmnmx2()`

HMNMX2: per half lane, both operands widened to F32 (F2F, exact), FMNMX with the predicate of bits 87-90 (true: min), narrowed
back and packed (lane 1 in the high half).

### `HalfSrc()`

A packed-half operand: register, swizzle (0 H1_H0, 1 F32, 2 H0_H0, 3 H1_H1, as Maxwell's), abs, neg. A: reg 24, swizzle
74-75, abs 73, neg 72. B in bits 32-39 (swizzle 60-61, abs 62, neg 63) or, for forms 2, 3 and 7, 64-71 (swizzle 81-82, abs 83,
neg 84). C in 64-71 (81-82, 83, 84). Immediates are a half pair as stored; constants take swizzle, abs and neg from 60-63.

### `Half()`

HADD2, HMUL2 and HFMA2 with packed-half results: saturate 77, FTZ 80, bit 76 the FMZ precision of HMUL2 and HFMA2. HFMA2.RELU
(79) clamps each lane at zero where the predicate in bits 87-90 holds; only PT is lowered. Measured on an NVIDIA GPU
(`tests/tensor_lowering_check.py`): a negative result or -0 becomes +0, +inf stays, -inf becomes 0, a NaN result stays NaN
(0x7fff). The sum goes to `TexOut` and integer operations build the mask of the half lanes to clear. Maxwell PRMT would do
that in one instruction and the translator implements it (patch 0021, `Instructions/InstEmitPermute.cs`); this keeps the
integer form, which is what was measured. F32 results (78), the H0_NH1 source (86) and absolute values where Maxwell has none
are not lowered. HADD2's second operand is B, or C for forms 2 and 3.

HADD2.F32 Rd, -RZ, b is the compiler's half-to-float conversion of one lane of b.

RELU on both half lanes of the sum x at once: each half h becomes |h| (its sign bit cleared), or 0 when h is a negative
number (sign set, not NaN). |h| > 0x7c00 means NaN, so |h| + 0x3ff carries into bit 15 of its half exactly for a NaN, and
never into the other half (|h| + 0x3ff < 0x10000). A NaN keeps the payload the host computed, with the sign cleared (the
hardware's is 0x7fff). Scratch writes are unguarded, Rd guarded. The steps: HFMA2 x; y = x & 0x7fff7fff (|h| per half); t = y
+ 0x03ff03ff; t = x & ~t (LOP.AND); t >>= 15; t &= 0x00010001 (bit 0 and bit 16: clear that half); t = (t << 16) - t
(ISCADD); Rd = y & ~t (LOP.AND with InvB bit 40, no predicate output, PT at 48).

### `Movm()`

MOVM.16.MT88 Rd, Ra (0x23a): an 8x8 matrix of 16-bit elements spread over the warp (lane t holds row t/4, columns 2(t%4) in the
low half and 2(t%4)+1 in the high half) is transposed into the same layout. Element (r, c) lives in lane 4r + c/2, half c%2, so
lane t takes both halves from lanes 8(t%4) + t/8 and that + 4, half (t/4)%2. Maxwell has no matrix move: two SHFL.IDX over the
whole warp (clamp 31, no predicate output), the half picked by a shift, ISCADD to pack. Scratch is written unguarded so every
lane takes part in the shuffles; only Rd is guarded. In the code: the lane id (S2R SR_LANEID), `8(t%4)`, `t/8`, then IADD32I +4
for the next row, `16 * ((t/4) % 2)` for the shift, and ISCADD (hi << 16) + lo.

### `Popc()`

POPC Rd, b (bit 63: of ~b).

### `F2fp()`

F2FP.PACK_AB Rd, a, b: half(a) in the high 16 bits, half(b) in the low (round to nearest). With `.MERGE_C` (bit 78) the high
half is the low 16 bits of the C operand instead.

### `SurfaceAccess()`

SUST.P and SULD.P (formatted, bound descriptor): coordinates from Ra, data (stores) at 32-39 or destination (loads), channel
mask 72-75, dimension 61-63 in Maxwell's surface numbering (1D, BUFFER_1D, ARRAY_1D, 2D, ARRAY_2D, 3D), descriptor offset
40-53 in bank 54-58. Strong stores (0x0010a000) are taken as plain ones.

### `Handle()`

The descriptor offset (bits 40-53, in words) of a bound texture or image. NVN2 compute programs keep their handles in one table
in the driver bank: texture slot k at start + 8k, image slot j at start + 8 * (textures + j), the start and counts from the
control section (job `nvn2_table`, `runtime/gfx/gfx_shader.c`). It is renumbered into the NVN1 layout the translator's host
binds by: textures at 0x20 + 8k, images at 0x120 + 8j.

### `TexBank()`

The bound texture descriptors are in bank 2 for graphics stages and bank 0 for compute (NVN2 keeps the compute handles in the
driver bank). The translator leaves the bank to the host, which reads the handle table as NVN1's c2.

### `Tld4()`

TLD4 (gather), 2D or ARRAY_2D: component 87-88, offset mode 76-77 (1: one offset register, 2: per-tap offsets in two
registers), depth compare 78, FP16 results 79, operands packed as TEX's. Maxwell TLD4: component 56-57, offset mode 54-55 (same
numbering), DC 50.

### `Plop3()`

PLOP3.LUT Pu, Pv, a, b, c: the table in bits 64-66 and 72-76, inputs a 87-90, b 77-80, c 68-71 (index | negate << 3), outputs
81-83 and 84-86 (the second with the table in bits 16-23). Each input becomes 0 or ~0 (SEL), LOP3 combines them and ISETP.NE
sets the output. Bit 67 (c a uniform predicate) is not lowered for the vector form. When c is UPn, `0 - ((RUP >> n) & 1)` gives
0 or ~0 straight from the uniform predicate state; UPT is ~0.

### `SharedAccess()`

LDS and STS: `[Ra << (stride ? stride + 1 : 0)` (+ a uniform register when bit 91 is set: bits 32-39 for loads, 64-71 for
stores) `+ offset 40-63]`, size 73-75 (as Maxwell's), stride 78-79. STS data at 32-39.

### `Bar()`

BAR.SYNC 0 for the whole workgroup (bit 80, `.DEFER_BLOCKING`, needs nothing here).

### `Membar()`

MEMBAR: Maxwell MEMBAR.GL whatever the scope. A barrier at least as wide as the one asked for orders the same accesses; the
decoder reads MEMBAR's level from bits 8-9 (CTA 0, GL 1, SYS 2), and the SPIR-V it makes is a device-scope memory barrier for
GL and SYS alike.

### `SetpExtended()`

ISETP.EX: the high-word half of a 64-bit compare. The low words' result is the predicate of bits 68-71; EQ is (high equal AND
low), NE (high different OR low), an ordering (high strictly ordered OR (high equal AND low)), signed with bit 73. The result
is combined with Pc (87-90) by the operation in 74-75 into P (81-83) and Q (84-86), as ISETP does: Maxwell ISETPs into a saved
scratch predicate (P6, or the highest one the instruction does not name), then PSETP. The scratch predicate is P6 unless the
instruction names it (low result, Pc, guard or a destination); it is saved with P2R and restored with R2P, and the combine is
`PSETP P, Q = (P6 AND PT) combine Pc`.

### `Ubrev()`

UBREV URd, URb: BREV on uniform registers (bit 91 marks the uniform datapath); SHR.BREV by 0.

### `Upopc()`

UPOPC URd, URb: POPC on uniform registers, lowered through POPC (0x309) with register fields naming uniform registers (as
`UniformAlu()` does).

### `Up2ur()`

UP2UR URd, UPR, URa, mask: P2R over the uniform predicates, byte 0 only: URd = (URa & ~mask) | (UP & mask), the mask in bits
32-38. `RUP` holds UPk in bit k. The sum that merges the two is an OR, because the bits are disjoint.

### `F2ipByte()`

F2IP.U8.F32 Rd, Ra, Rb, RZ (opcode 0x243): two floats converted to unsigned bytes and packed into the low half of Rd. Rb's byte
goes in bits 0-7, Ra's byte in bits 8-15, and bits 16-31 are zero. With Ra = RZ only Rb's byte is written. W1 holds only Rb (bits
32-39), and the C operand (bits 64-71) must be RZ. Rounding is in bits 78-79, using the same codes as Maxwell's F2I RoundMode
(bits 39-40):

```
W2 0x0000c4ff: bits 78-79 = 3, round toward zero;
W2 0x000004ff: bits 78-79 = 0, round to nearest even. The compiler uses this form for unorm values it has
               already multiplied by 255.
```

Each byte goes through NaN -> 0, a float clamp to [0, 255], then F2I.U32.F32 with that rounding. The clamp has to be explicit. The
translator's F2I (`Instructions/InstEmitConversion.cs` `EmitF2I`) clamps only U16 and S16 destinations, and IDstFmt has no U8, so a
plain F2I.U8 lets values above 255 through. It also feeds NaN to FMax, whose SPIR-V result is undefined.

The conversion of one source to an integer 0-255, steps 1-4 working in a scratch register t without a guard:

1. FSET.NUM.AND t = (src is not NaN) ? 0xffffffff : 0 (FComp 7 in 48-51, source predicate PT in 39-41, BVal clear so the result
   is an integer mask);
2. LOP.AND t = src & t: NaN becomes +0.0 (destination predicate PT in 48-50);
3. FMNMX t = max(t, 0.0): the immediate form, predicate !PT (39-42) selects the maximum;
4. FMNMX t = min(t, 255.0): 255.0f is 0x437f0000, whose top 20 bits 0x437f0 fit the immediate field;
5. F2I.U32.F32 dst = t, with the instruction's rounding (IDstFmt U32 in 8-9, SrcFmt F32 in 10-11, FTZ 44); this step writes dst and
   is guarded only when dst is the guest register.

A single byte converts straight into Rd: steps 1-4 read b and write only SA, so this is safe when d == b. Both bytes go to scratch
before Rd is written, so d may alias a or b; the last step is ISCADD Rd = (SB << 8) + SA, and since both values are 0-255 the sum
equals the OR of the two bytes.

### `Txd()`

TXD (0xb6c): a sample with explicit derivatives, 2D or ARRAY_2D, bound descriptor. Fields as TEX's: Rd 16-23, Ra 24-31 (x, y, then
for ARRAY_2D the layer as an integer in its low 16 bits), Rb 32-39 (the four derivatives, interleaved: dx.x, dy.x, dx.y, dy.y),
descriptor word offset 40-53 in bank 54-58, dimension 61-63, second destination 64-71, mask 72-75, bit 90 no-dependency. Offsets
(76), FP16 results (79) and the bindless forms (59-60) are not lowered. Bits 81-84 are set in every TXD seen (81-83: no sparse
predicate).

Maxwell TXD (0xde00) takes the coordinates and the layer the same way in Ra.., but the translator's `EmitTxd` reads Rb.. as dPdx (2
values) then dPdy (2 values), so the derivatives are reordered on the way into `TexMeta`: the SM86 order is dx.x, dy.x, dx.y, dy.y,
the translator's Maxwell order dx.x, dx.y, dy.x, dy.y. With no second destination the third and fourth channels are dropped (SM70+
register pairs), so the mask handed to Maxwell keeps only its two lowest channels (drop the lowest channel, then the next: what is
left has no destination) and `TexResults()` writes Rd, Rd+1; otherwise it writes Rd, Rd+1 and then the second destination, which need
not follow Rd. A TXD that writes nothing (Rd and the second destination RZ) is dropped: sampling has no side effects.

### `Ldsm()`

LDSM.16.M88.{1,2,4} and LDSM.16.MT88.{1,2,4} (ldmatrix): count = 1 << bits 72-73 (1, 2 or 4) 8x8 matrices of 16-bit elements from
shared memory into Rd..Rd+count-1 (Rd aligned to count). Lanes 8m..8m+7 hold, in Ra, the byte addresses of rows 0-7 of matrix m; bit
91 adds a uniform register (bits 32-39, as in `SharedAccess()`) and every row adds the immediate offset 40-63. Without transpose (bit 78
clear) lane t receives in Rd+m the 32 bits at row t/4, bytes 4(t%4)..4(t%4)+3 of matrix m. With transpose (.MT88) it receives column t/4
of row 2(t%4) in the low half and of row 2(t%4)+1 in the high half.

Maxwell has no matrix load, so each lane fetches the row address it needs from the lane that holds it (SHFL.IDX across the whole warp),
adds its own column and loads with LDS: one LDS.32 per matrix, or for .MT88 two LDS.U16 per matrix joined by ISCADD (high << 16) + low.
Address arithmetic and the shuffles are unguarded scratch writes so every lane takes part in the shuffles (the hardware needs the whole
warp too); the loads and the writes to Rd are guarded by the instruction's predicate.

Scratch: `SX` the lane id, then the column bytes (non-transposed); `TexCoord` the source lane of row 0 (or of row 2(t%4)), `TexCoord+1` the
lane of later matrices (or the column bytes for .MT88), `TexCoord+2` the lane for .MT88; `SA` the fetched row address; `SC` the base address
when it needs a copy; `TexMeta` and `TexMeta+1` the two halves.

In the code: word 2 may hold only the size 72-73 (0x300), the transpose 78 (0x4000) and the uniform offset 91 (0x08000000). A load into RZ
has no visible effect and is dropped. A destination that is also the base would be overwritten before the later matrices fetch their rows.
The unguarded Maxwell helpers are SHR and SHL by an immediate (unsigned), IADD32I, and SHFL.IDX of the base address from a lane held in a
register, clamp 31 with segment mask 0 (the whole warp), valid predicate to PT. The loads are LDS d, [a + offset] with the size as Maxwell's
LsSize2 (2 U16, 4 B32). The lane id is read with S2R SR_LANEID (0). Non-transposed: `TexCoord = t >> 2` is the lane holding row t/4 of matrix
0, `SX = (t & 3) << 2` the column bytes 4(t%4), loaded with LDS.32. Transposed: `TexCoord << 1` is the lane holding row 2(t%4) of matrix 0,
`TexCoord + 1 << 1` the column bytes 2(t/4), loaded with LDS.U16 (zero-extended), joined by ISCADD Rd+m = (high << 16) + low.

### `Hmma()`

HMMA.1688 and HMMA.16816 Rd, Ra, Rb, Rc with F16 inputs: a warp-wide matrix multiply-accumulate D(16x8) = A(16xK) * B(Kx8) + C(16x8), K = 8, or 16
when bit 75 is set. Bit 76 selects F32 accumulators and results (.F32: C and D are four registers each) instead of F16 ones (.F16: a register
pair). Fields: D 16-23, A 24-31 (K/4 registers), B 32-39 (K/8 registers), C 64-71 (RZ means a zero accumulator). With g = lane / 4 and q = lane % 4,
each lane holds (the lower-numbered column or k in the low half of every packed register):

```
A register 2j + r: row g + 8r, k 8j + 2q and 8j + 2q + 1   (j is 0 only when K = 8)
B register j:      k 8j + 2q and 8j + 2q + 1, column g
C / D, .F16:       register r holds row g + 8r, columns 2q and 2q + 1
C / D, .F32:       register 2r + c holds row g + 8r, column 2q + c
```

Maxwell has no tensor instructions, so the product is expanded per lane. For each k pair (2p, 2p + 1) the lane fetches the A word of its own rows from
lane 4g + p % 4 and, for each of its two columns n = 2q + c, the B word from lane 4n + p % 4 (SHFL.IDX), widens the halves to F32 (F2F.F32.F16, exact) and
accumulates with FFMA in F32 (an F16 x F16 product is exact in F32, so the step rounds once whether or not the host fuses it).

The .F16 form rounds to F16 once, after all K products, as the hardware does: it does not round between the two eight-k halves of HMMA.16816. Measured on
an NVIDIA GPU (`tests/tensor_lowering_check.py` compares this lowering with those results): a first-half sum of 65536 that the second half cancels gives 0,
which an F16 rounding after the first half turns into +inf, and 1 + 2^-11 + 2^-11 split over the halves gives 1 + 2^-10, which that rounding turns into 1. The
F16 results are then packed as `F2fp()` does (F2F.F16 writes the low half and zeroes the high half, ISCADD merges the column pair).

The work runs unguarded because every lane must supply its fragments to the shuffles; only the result writes take the instruction's guard. Scratch is
R239-R252 (this file's scratch range, see the header); the guest operands are never there (guest and uniform registers end below R237, spill temporaries and
uniform registers are R156-R235).

The scratch registers: `laneA` 239 is 4g, the lane of A's row group for k pair 0; `laneB` 240 is 8q, the lane holding B column 2q for k pair 0; `lane` 241 the
lane of the current shuffle; `word` 242 the shuffled packed-half word; `aw` 243-246 the A element (row g + 8r, k 2p + h) at aw + 2r + h, F32; `bw` 247-248 the B
element (k 2p + h, current column) at bw + h, F32; `acc` 249-252 the accumulator (row g + 8r, column 2q + c) at acc + 2r + c, F32. The local helpers: `widen()` is
F2F.F32.F16 target, src.H0 or .H1; `narrow()` is F2F.F16.F32 t, t (round to nearest; high half zero); `shuffle()` is SHFL.IDX PT, target, src, laneReg, 0x1f (as
`Redux()`); `laneAt()` gives baseLane + offset in `lane` (IADD32I), or baseLane itself.

In the code: a fragment base must be aligned to its size and the whole fragment below RZ (RZ itself reads as zeros). Word 1 above B, word 2 other than C, the
shape (75) and the accumulator type (76), and word 3 bits 96-104 and 126-127 select modes (bit 74 another shape, HMMA.1684; other input types) that are not lowered.
A D of RZ has no result and no other effect. The register k of a fragment keeps RZ as RZ; `Gpr()` maps spilled guest registers to this instruction's temporaries.
The accumulators come from C, or zero: accumulator 2r + col is register 2r + col of an .F32 C, half col of register r of an .F16 C. The lane bases are made 8q first (it
needs the raw lane id: S2R SR_LANEID, `& 3` is q, `<< 3` is 8q) and then 4g (`& 0x1c`). In the loop `pq = p & 3` is the source lanes' q for this k pair and `j = p >> 2`
the 8-k block of the fragments; the accumulation is FFMA t = A(r, 2p + h) * B(2p + h, col) + t. For .F32 the D register 2r + col is accumulator 2r + col; for .F16 each sum
is rounded once to F16, then D register r holds column 2q + 1 in the high half and column 2q in the low half (ISCADD (hi << 16) + lo).

### `Uflo()`

UFLO URd, URb: FLO on uniform registers (bit 74 `.SH`, bit 63 of ~b).

### `I2f()`

I2F: source signed (bit 74) and size (84-85: 8, 16, 32 bits, its byte or half in 60-61), destination size (75-76: F16, F32, F64), rounding 78-79. Maxwell I2F: ISrcFmt
(size code in 10-11, signed in bit 13), ByteSel, DstFmt.

### `LocalAccess()`

STL and LDL (local memory) at [Ra + offset 40-63], size 73-75 (U8 S8 U16 S16 32 64 128); 64 and 128 bits go as 32-bit words. STL data at 32-39. With bit 91 the address adds a
uniform register URb (STL 0x987, LDL 0x983 in that form): a store's at 64-69, a load's at 32-37 (its B field; Ocarina's mesh programs write that register just before the
access). Ra + URb goes to a scratch register first, or URb's register is the address when Ra is RZ.

### `IpaIndexed()`

IPA with the attribute indexed by a uniform register (bits 24-31): Maxwell IPA.IDX.PASS with the whole byte address in Ra (an IADD32I of attr * 4). As `Ipa()`: the value
times 1/w, which the program multiplies by w itself.

### `UldcIndexed()`

ULDC URd, c[bank][URa + offset]: Maxwell LDC with a register index; width 73-75 as LDC's.

### `Brx()`

BRX Ra and BRXU URa with the program start as base (the offset makes the target Ra itself): a switch. The compiler loads Ra from a jump table in c1 of native byte addresses,
LDC Ra, c[0x1][Rx + base], after clamping the index (IMNMX.U32 Ry, Ry, bound; SHL Rx, Ry, 2). The translator's BRX compares the register with the lowered addresses, so it
cannot take native ones; each table entry becomes a compare and branch instead: IADD32I.CC RZ, Ra, -target; BRA CC.EQ to the target's lowered code, the last entry also
unconditionally.

### `BrxTargets()`

The jump table behind a BRX register: the LDC (or, for BRXU, indexed ULDC) of bank 1 that last wrote it in the straight-line code before the BRX, and its entry count from the
IMNMX bound of the index feeding it. The scan walks back over straight-line code only: control flow stops it, except BSSY, BSYNC and WARPSYNC, which branch nowhere and write no
register (the compiler puts a BSSY for the switch's reconvergence between the IMNMX bound and the SHL); the uniform datapath (ULDC, UMOV and the U* ALU ops, base 0x080-0x0bf;
UISETP and UPLOP3 write predicates) is looked through. The bound is the index register of the load, written by SHL x, 2 from an IMNMX.U32 with an immediate; or IMNMX or UIMNMX
with an immediate bound, or SEL or USEL Rx, Rx, bound under the compare that clamps it (the uniform switches: UISETP.GT P0, URx, bound; USEL URx, URx, bound, P0); or the register
form, the bound in a register that a MOV (UMOV) of an immediate set before it: SEL Rx, Rx, Rb under ISETP Rx, Rb, or IMNMX Rx, Rx, Rb; either source may be the bound, the other is
the index.

### `Call()`

CALL.REL.NOINC (relative, the offset as BRA's) pushes no return address: it is a jump. The compiler makes a call of it by putting the address after the CALL in a register first (MOV
Rn, imm, which the scheduler may hoist dozens of instructions, within the straight-line code before the CALL) for the callee's RET.REL.NODEC Rn; such a CALL becomes Maxwell CAL and
its RET Maxwell RET (the translator keeps the call stack, so the link register is not written). Without that MOV it is a plain, possibly predicated, jump (`@P0 CALL.NOINC` over a BRA)
and becomes BRA: as CAL it made functions that call each other, a recursive call graph Vulkan forbids and NVIDIA's compiler inlines until its stack overflows. The search for that MOV
stops at control flow (opcode bases 0x140-0x15f): the MOV would not reach the CALL. A predicated CALL becomes a BRA under the CALL's own predicate that skips the call unless the guard
holds, since Maxwell CAL has no predicate. The CAL's predicate field is 0, as Maxwell CAL encodes it: the translator's `Decoder` reads a CAL whose field says PT as an unconditional branch
and decodes nothing after it (`Decoder.IsUnconditionalBranch`; patch 0025 makes the block after a CAL its successor).

### `Exit()`

EXIT, with an optional second condition Pc in bits 87-90: exits when the guard and Pc hold. With both conditions the code skips the exit (a BRA under the inverted guard) unless the guard
holds.

### `Bra()`

BRA: the byte offset from the next instruction in bits 34-81 (sign-extended), mode in bits 32-33 (`.DIV` 2: taken only on a diverged warp, never here; `.CONV` 3: taken on a converged
warp, always here), an extra condition predicate in bits 87-90; with both conditions the branch is skipped unless the guard holds.

### `Lower()`

`code` is the NVN2 program as stored (graphics: 0x80-byte header then instructions; compute: instructions only), `size` its byte length from the control section (+0x38). It returns the
Maxwell program in the translator's input layout. `mesh` is a task or mesh program (graphics false): its 0x80-byte header is read for the output map and dropped, and the program is
lowered as a compute program.

`localBytes` is the local memory size the lowered program needs when that changed (spill mode), else 0. Graphics programs carry it in their header already; compute and task and mesh
programs need it from the translator's host (job `local_mem`). `computeLocal` is a compute program's own local memory in bytes, where its spill area starts (0: the translator's compute
default of 0x1000). The local memory after the program's own is the header's sizes (the translator's low + high + CRS / 32), or for a compute program its own size (`computeLocal`), the
translator's compute default (0x1000) when not given. For a graphics program in spill mode the header's low local memory size covers the spill area too. The program ends with a closing
EXIT after the last instruction, so a branch to the end lands somewhere.

## `tools/xlate/patches/0001-keep-call-arguments-in-variables.patch`

### `Optimize()`

SPIR-V passes call arguments by pointer to a variable (`StructuredProgram` copies them into temporaries); folding an
expression into a call argument breaks `GenerateCall`.

## `tools/xlate/patches/0002-keep-live-call-sources-when-removing-dead-node.patch`

### `RemoveNode()`

Found 2026-10-16. Only follow into a producer that will itself be removed. An operation with side effects (a call, an
atomic) stays in the block even when its result is unused, so its sources are still live: stripping their use lists here
made the next DCE pass delete the whole chain feeding a global-memory atomic turned into a helper call, which then read
an uninitialised value (the sun-visibility kernel; the reduction kernel `c7830fac` lost its atomicMin).

## `tools/xlate/patches/0003-keep-side-effect-assignments-in-the-ast-optimizer.patch`

### `Optimize()`

Found 2026-10-16. An atomic, a call or an image atomic whose result is unused (Maxwell RED, ATOM with an RZ destination)
stays a statement in place: propagating it would move the side effect to its use, and removing the assignment removed the
operation itself (the reduction kernel `c7830fac` lost its atomicMin on 2026-10-13; every translation ran in DebugMode
since, to avoid this).

## `tools/xlate/patches/0004-no-else-if-flattening.patch`

### `RemoveEmptyBlocks()`

Found 2026-10-16. The else-if flattening (`else { if (c) A else B }` into `else if (c) A else B`) is disabled. The SPIR-V
backend gives the else-if the same merge block as the if before it, and SPIRV-Cross then drops the trailing else of the
chain: fragment shader `1870878a` lost three loops with an atomic max (a feedback write) and a discard (a diagnosis script
found 12 variants losing atomics and 83 changing discards). The nested form is what DebugMode always produced, because its
comment nodes keep every block non-empty and this branch never ran.

## `tools/xlate/patches/0005-declare-storage-image-write-without-format.patch`

### `DeclareImages()`

Found 2026-10-20. An image declared without a format (`QueryHostSupportsImageLoadFormatted`) that the shader stores to needs
`StorageImageWriteWithoutFormat`; upstream never declares it, so spirv-val rejected 22 agl_technique_pfx compute shaders with
formatted SUST. Vulkan's `shaderStorageImageWriteWithoutFormat` feature backs it. A read of such an image needs
`StorageImageReadWithoutFormat`, which `GenerateImageLoad` declares (patch 0039).

## `tools/xlate/patches/0006-initialise-unlinked-vertex-outputs.patch`

### `EmitOutputsInitialization()`

Found 2026-10-22. The host translates each stage on its own (no `SetNextStage`), so the components the next stage reads are
unknown. Maxwell reads an unwritten output component as (0, 0, 0, 1) (a VS writing xyz of a varying the FS divides by w);
the patch starts every component of every written output there, as a linked pipeline would for the components the next
stage reads. The host adds the outputs the VS never writes (`runtime/vk/vk_pipeline.c`).

## `tools/xlate/patches/0007-position-always-invariant.patch`

### `DeclarePerVertexBlock()`

Maxwell computes a position identically in every shader that runs the same code (a depth pre-pass drawn again with EQUAL), so
the position is always invariant, not only with the `ReducedPrecision` job flag.

## `tools/xlate/patches/0008-point-size-from-support-buffer.patch`

### `EmitStart()`

The point size is NVN state (`SetPointSize`), not a translation constant: it is read from the support buffer, which the host
fills per draw (`runtime/vk/vk_exec_draw.c` `support_fill()`). A shader that writes `gl_PointSize` itself overwrites this
store.

## `tools/xlate/patches/0009-round-d16-array-compare-reference.patch`

### `GenerateTextureSample()`

The shadow cascades are D16 array textures. Maxwell rounds the compare reference to the texture's 16-bit precision before
the compare; Vulkan drivers may compare the full float (AMD does), so a lit surface fails its own compare by a fraction of a
step and the whole face reads as shadowed. Array compares only: in NX2Saria those are the D16 cascades.

## `tools/xlate/patches/0010-pcss-for-cascade-compares.patch`

### `GeneratePcssSample()`

Percentage-closer soft shadows for the sun. The deferred lighting shaders take the shadow as four explicit-LOD compares on a
2D array (the cascades) around the receiver; each of those becomes a PCSS lookup when the support buffer's `pcss.x` is above 0
(`runtime/vk/vk_exec_draw.c` `support_fill()`, the `PCSS` setting, `NX2SARIA_PCSS`): a blocker search reads the raw depths at
eight points within `pcss.w` (UV), the average depth of those nearer the light than the receiver gives the penumbra width
(receiver - blocker) * `pcss.x`, clamped to `pcss.y`..`pcss.z` (UV), and eight compares on a disc of that radius average to the
result. With `pcss.x` at 0 the original single compare runs. The cascades are orthographic, so the depth difference is a
distance along the light.

The `enabled` test (`FOrdGreaterThan(b, lightSize, zero)`) is made before the merge: it must precede the branch.

## `tools/xlate/patches/0011-shadow-filter-spread.patch`

### `IsShadowSpread()`

The spread of the sun shadow filter. The deferred lighting shaders take the sun shadow as four compares at the receiver plus
or minus h on the cascade map, h = 0.5 * c[56].xy (UV) of their lighting block (`fp_c9`, or `fp_c5` in some), the same in every
cascade. In the near cascade the map is sharp enough that the four copies of an edge show apart. In a fragment shader that has
a 2D array shadow sampler, reads of element 56 .x and .y from any constant buffer but `fp_c4` (which holds the cascade
matrices, row 56 being cascade 3's depth row) are multiplied by the support buffer's `shadow_spread.x`
(`runtime/vk/vk_exec_draw.c` `support_fill()`, set by `NX2SARIA_SHADOW_SCALE` as 1 over the scale; 1 keeps the game's spread).

## `tools/xlate/patches/0012-bitfield-fields-past-bit-31.patch`

### `EmitBfe()`

Maxwell's BFE (as PTX `bfe`) cuts a field that runs past bit 31 there, and a field that starts past it gives 0, or bit 31
repeated when signed and the size is not 0. SPIR-V leaves an offset or offset + count over 32 undefined, and AMD's bitfield
instructions take offset and width modulo 32. The Depths terrain vertex shaders take position and size from a register
(BFE.R), so they are clamped into the defined range here; constant fields inside the word are emitted as before. The clamped
extract gave 0 for a field that starts past bit 31; a signed one is bit 31 repeated.

### `ClampBitfield()`

The position and size of a bitfield cut to the 32-bit word: the size shrinks to what is left of the word after the position
(0 for a position of 32 or more) and the position stays at most 31, so offset and offset + count stay inside the range SPIR-V
defines.

### `EmitBfi()`

As in `EmitBfe()`, a field past bit 31 is cut there; one that starts past it inserts nothing (size 0 after the clamp), so C
comes back unchanged, as on Maxwell.

## `tools/xlate/patches/0013-funnel-shift-by-zero.patch`

### `EmitShf()`

A shift by 0 shifts the other word by 32, which SPIR-V leaves undefined; AMD's shift instructions take the amount's low 5 bits
and give A | C. Maxwell gives the unshifted word: C for SHF.L, A for SHF.R, 32- and 64-bit alike. The Depths terrain vertex
shaders shift by registers (SHF.L.R, SHF.R.R). The patch takes the shift amount as a constant, when it is one (before the mask
makes it an operation).

## `tools/xlate/patches/0015-motion-previous-position.patch`

### `Transforms/MotionPrevious.cs`

Last frame's position for per-object motion vectors (`runtime/vk/vk_exec_draw.c`, `runtime/vk/vk_mvprev.c`). A vertex shader's
position depends on uniform banks of this frame: the camera (c4), the object's place (c7), its bones (c5), the clock that moves
wind and water (c14), and so on. Every operation the position depends on that reads one of the user banks c3..c16, directly or
through other values, is computed a second time beside the original, reading slot bank + 15 (18..31) instead, where the runtime
binds that bank's block of last frame; the position this gives is written to a free user output. Control flow stays the
original's. Operations that cannot be repeated (stores, texture operations) keep their original result. The runtime gets the
output location and the banks the position depends on (`ReportMotionPrevious`): an object with none of them changed since last
frame held still.

### `Run()`

Returns the output location written (-1: none free, or no position store), and in `banks` the mask of the banks (bit n: cn) the
position depends on. The steps, in order:

1. What the position depends on: back from the values the position stores write, through every operation and phi that defines
   them.
2. The banks the slice reads, and the bindings of those it loads with a computed offset to their last-frame slot's (only these
   get one: a binding is declared in the SPIR-V whether used or not, and the host's layout comes from the used ones). Direct
   operands (`c[slot][offset]`) get theirs when the structured program is made.
3. Which of the slice's values depend on those banks, to a fixed point (phis carry it around loops).
4. A copy of each such operation beside it, with new destinations.
5. The copies' sources: last frame's values, the remapped banks.
6. Each position store also writes last frame's position to the output.

### `QueryMotionPrevious()`

True when a vertex shader should also write last frame's position (`Transforms/MotionPrevious.cs`); `ReportMotionPrevious()`
gets the user output location it went to (-1: none) and the banks the position depends on (bit n: cn).

### `ResourceManager()`

The constant buffer binding map has 32 slots; slots 18-31 are for `Transforms/MotionPrevious.cs`.

## `tools/xlate/patches/0016-zero-locals-job-flag.patch`

### `DeclareLocals()`

On hosts that ask for it (Mesa's compilers fold undefined values freely), a register read on a path that did not write it reads
0 instead of an undefined value.

### `QueryZeroLocals()`

True when function-local variables start at 0 (`CodeGen/Spirv/Declarations.cs` `DeclareLocals()`).

## `tools/xlate/patches/0017-goto-elimination-outer-loop-exits.patch`

### `_newTemp`

Makes the flags `RouteOuterExits()` needs (`StructuredProgramContext.NewTemp`).

### `RouteOuterExits()`

A loop made here around statements that already hold a break or continue (made by `MoveOutward` or `EncloseDoWhile` for an
enclosing loop) would take them as its own: the break then left only the new loop and the enclosing one never ended (a GPU hang
in fragment shaders whose light loop holds a BRX switch, lowered to compares and branches by `AmpereLowering`). Each such exit
now sets a flag and breaks the new loop; after it the flag repeats the exit for the enclosing loop.

### `CollectExits()`

The breaks and continues in the block that belong to a loop around it (those inside a nested loop are its own).

## `tools/xlate/patches/0018-integer-image-formats.patch`

### `GetTextureFormat()`

An integer image still needs its format: without one it is declared float, and a store of raw words (Ocarina packs R11G11B10
itself and stores it through an R32UI view) converts them.

## `tools/xlate/patches/0019-fragment-depth-register.patch`

### `GetDepthRegister()`

Every render target with any component enabled takes four registers (the colour outputs above), then the sample mask when
written, then one register is skipped. The component count was used, which matches only when every enabled target writes all
four: Ocarina's depth downsample (targets 0 and 2, .x each) read its depth from R3, never written, and wrote 0 (all its fog then
sat at the near plane). The patch counts the way the hardware's fragment exit does.

## `tools/xlate/patches/0020-storage-base-not-from-c1.patch`

### `FindUniqueBaseAddressCb()`

c1 holds the compiler's constants (BRX jump tables, offsets), never a buffer address; an address that adds one of them to a
pointer from another bank (Ocarina's NVN2 compute: a push-constant pointer in c0 plus the constant 12 from c1) has the pointer
as its base. Taking c1 sent those stores to nothing.

## `tools/xlate/patches/0021-prmt-byte-permute.patch`

### `Instructions/InstEmitPermute.cs`

PRMT (byte permute). Upstream Ryujinx only logged it as not implemented, so the destination kept its old value; the SM86
lowering (`tools/xlate/AmpereLowering.cs` `Prmt()`, the HFMA2.RELU sign mask in `Half()`) emits it for every byte permute of
the Switch 2 shaders (82 pixel, 303 vertex and 277 compute programs of Ocarina), which lost them. Rd byte i is byte k of the 8
bytes {C, A} (A bytes 0-3, C bytes 4-7). In the default mode k is nibble i of B and its bit 3 replaces the byte with its sign
(0x00 or 0xff); the other modes take k from B bits 0-1 alone, as the PTX `prmt` modes f4e, b4e, rc8, ecl, ecr and rc16 define.

### `EmitPrmt()`

`low` is the start byte of the special modes (B bits 0-1). Per result byte, `index` is 0-7, the source byte of result byte i, and
`sign` is non-zero to replicate that byte's sign bit (default mode only).

## `tools/xlate/patches/0022-global-memory-through-pointers.patch`

### `GtsContext`

`PointerWords` holds the 32-bit words the program loaded from a storage buffer at a constant byte offset (the halves of a pointer
the buffer holds: Ocarina's NVN2 shaders read pointer tables through c0), and the local or shared memory words such a value was
spilled to (`_pointerMemory`). `FindBaseInAddTree()` takes them as buffer bases.

### `NotePointerStore()`

A store of a pointer word, of one reloaded from memory (the spills of `tools/xlate/AmpereLowering.cs` store every reloaded
register back), or of a sum with exactly one such term (a pointer advanced by an index, as IMAD.WIDE leaves it) maps the memory
word to that pointer; any other store unmaps it.

### `PointerWord`

A word loaded from the storage buffer whose address is at `c[Slot][Offset]` (word offset), `ByteOffset` bytes into that buffer.

### `SearchResult`

`Base` is the base address when it is not `c[SbCbSlot][SbCbOffset]` (a pointer loaded from memory).

### `ReplaceGlobalMemoryWithStorage()`

A 32-bit load at a constant offset of a buffer whose address is in a constant buffer may be half of a pointer stored there;
`FindBaseInAddTree()` takes such words as bases of later accesses.

### `TryGenerateMultiTargetStorageOp()`

With one candidate the word after the address is not needed to tell buffers apart, and it is not always a size: an NVN2 compute
program's pushed constants hold bare pointers, which the host binds up to the end of their memory
(`runtime/vk/vk_exec_draw.c` `push_ptr()`). Robust buffer access bounds the rest.

### `DescribeAddress()`

The expression an unresolved address comes from, for the note (diagnosis only).

### `PointerSlotFlag`

Storage buffers whose address is a pointer the program loaded from another storage buffer get a slot of their own: `SbCbSlot` is
`PointerSlotFlag` | the slot of the outer buffer's address, `SbCbOffset` its word offset (bits 0-9) | the pointer's byte offset
in the outer buffer / 8 (bits 10-15). The host reads the pointer from the outer buffer when it binds the stage
(`tools/xlate/Program.cs` `Translate()` writes the slot as `ptr` in `res.json`).

### `AddTerms()`

The terms of an integer sum (through Add and Copy), at most 16; false when there are more.

### `TryGetBaseTerm()`

A term of an address that can be its base: a 64-bit-aligned constant buffer word outside c1 (patch 0020 says why), or the low
half of a pointer loaded from a storage buffer (directly or back from where it was spilled). A phi is a base term when all its
sources that are defined are the same one (phis it reaches again are part of a loop and say nothing): a pointer loaded in a
branch or before a loop.

### `FindBaseInAddTree()`

The base of an address that `FindUniqueBaseAddressCb()` does not see: its low word is a sum with exactly one term that can be a
base (`TryGetBaseTerm()`), anywhere in the sum (Ocarina's compute shaders add c0[0x110] to a sum of indices; its pointer tables
give vertex, pixel and mesh shaders addresses like ptr + index * 16), and the high word is a sum with that base's high word as a
term (an index or offset that happens to sit in c0 is not taken for a base). It inserts the offset from the base before the
access. The base is the pointer as the outer buffer holds it, loaded again here: the term may be a pointer advanced by an index,
or a value whose load does not dominate this access.

### `OuterWordOffset()`

The word index of a pointer's low half in the outer buffer, as `GenerateInlineStorageOp` addresses that buffer.

## `tools/xlate/patches/0023-float-atomic-add.patch`

### `EmitAtomicOp()`

A float add (RED and ATOM `.F32.FTZ.RN`), which accumulators of light and fog use, was dropped here. It is marked FP32 and
becomes a compare-and-swap loop with a float add once `GlobalToStorage` knows its buffer (`TryGenerateStorageOp()`).

### `CanUseInlineStorageOp()`

A float atomic add has no inline form (the SPIR-V backend only adds integers): it takes the helper path, whose
`TryGenerateStorageOp()` writes a compare-and-swap loop.

### `TryGenerateStorageOp()`

The word is read, the float sum swapped in if the word is still the one read, and the loop repeats otherwise
(`InstEmitMemory` `EmitAtomicOp()` marks these).

## `tools/xlate/patches/0024-red-signed-offset.patch`

### `Red()`

The 20-bit offset is signed, as Atom reads it; unsigned, a reduction at -12 (the culling's group counts written before a record)
landed 1 MiB further on.

## `tools/xlate/patches/0025-call-falls-through.patch`

### `IsUnconditionalBranch()`

A call returns to the next instruction, so the block after a CAL is its successor. Taken for a branch, that block lost its only
predecessor and was dropped (`AmpereLowering` emits CAL for SM86 CALL and RET; Ocarina's culling writes its draw lists after
one).

## `tools/xlate/patches/0026-subgroup-ops-stay-in-place.patch`

### `HasSideEffects()`

A subgroup operation reads the other lanes, so it must stay where it was: moved into a branch it sees only the lanes that took
the branch (Ocarina's culling counted 1 of 32).

## `tools/xlate/patches/0027-fragment-output-nan-guard.patch`

### `PrepareForReturn()`

A float colour output carries no NaN or infinity on to its target: one NaN texel spreads through the averages of bloom, blur and
downsample passes into blocks of black or white. NaN becomes 0 and the rest is clamped to +-1e30; integer targets keep their
bits.

## `tools/xlate/patches/0028-storage-tables-at-dynamic-offsets.patch`

### `GetConstantBufferSlotOfBinding()`

The constant buffer slot that was given this binding, -1 when none was (no binding is created).

### `AddTableCandidates()`

A base read from a constant buffer at a run-time offset is an entry of a table of {u64 address, u32 size} descriptors (Ocarina's
NVN2 compute picks a storage slot of c0's table by index: `c0[x * 16 + 0xa0]`, `c0[{5,6,7} << 4]`). Every entry the offset can
reach becomes a candidate of the multi-target helper, which uses the one whose range holds the address: E + C gives C, C + 16 ...
C + 240; phi(constants) << 4 gives each. The vector index is `(E >> 2) >> 2` (`EmitLoadConstant`): E is the byte offset.

### `FindDynamicCbLoad()`

The constant buffer load with a non-constant offset an address is built on (through Add and Copy), or null.

## `tools/xlate/patches/0029-more-storage-buffer-slots.patch`

### `RunPass()`

The store becomes an unused copy in place instead of leaving the list: the loop goes on from `node.Next`, which a removed node no
longer has, so every global access after it in the block stayed global and failed the whole translation.

### `ResourceManager()`

64 storage buffer slots (the width of `_sbSlotWritten`), not 16: Ocarina's NVN2 compute programs reach more than 16 buffers
through their pushed pointers and pointer tables, and every access to a buffer past the 16th found no slot.

## `tools/xlate/patches/0030-global-memory-through-device-addresses.patch`

### `GetDeviceAddressPointer()`

The device address table (`Translation/Optimizations/GlobalToStorage.cs` `TryKeepDeviceAddressAccess()`) is a storage buffer of
32-bit words the host keeps (`runtime/vk/vk_gpa.c`):

```
words 0-1   the device address of a zeroed 4 KiB buffer, for addresses no page maps
word 2      the word index of the records
words 16..  65536 first-level entries, one per 16 MiB of the 40-bit GPU address space: the index of the
            second-level block, 0 for none (block 0 stays zero)
word 65552  second-level blocks of 4096 entries, one per 4 KiB page: the record of the buffer that holds
            the page, 0 for none
records     two words each, the buffer's device address minus its GPU address (low word first); the host
            never changes a record a page names, so a page entry read at any time gives a whole one
```

The pointer addresses the 32-bit word at the address's 4-byte-aligned word. Patch 0034 changes the records.

### `GenerateDeviceAddressLoadOrStore()`

The sources are the table binding, the address's low and high words, and the value for a store. 8- and 16-bit accesses read the
word and extract the bytes; their stores clear and set them with two atomics. The scope of those atomics is the device (scope
constant 1).

### `GetStoragePointer()`

Atomics on the device address table's pointers (`GenerateDeviceAddressLoadOrStore()` covers loads and stores): the sources are the
table binding and the address's two words.

### `Generate()`

`SpirvGenerator.cs`: global memory through the device address table (`Instructions.cs` `GetDeviceAddressPointer()`).

### `QueryHostSupportsBufferDeviceAddress()`

Queries whether the host binds a device address table (GPU address pages to buffer device addresses) for global memory accesses
whose storage buffer the translator cannot find.

### `UsesDeviceAddresses`

Global memory operations go through the device address table (`ResourceManager` `TryGetDeviceAddressTableBinding()`); the SPIR-V
module uses the `PhysicalStorageBuffer64` addressing model.

### `RunPass()`

A global access no storage buffer serves (its address is a pointer the program read from memory at an index, a phi of such
pointers and constant buffer ones, or past the slots) stays a global access, with the device address table's binding as a new
first source: the SPIR-V back end looks the address's page up in the table and accesses the buffer device address it gives
(`CodeGen/Spirv/Instructions.cs` `GetDeviceAddressPointer()`). An access the table cannot serve (a float atomic, which needs the
loop of `TryGenerateStorageOp()`) keeps the old fallback. The operation is replaced in place, so the pass goes on from the same
node.

### `TryGenerateMultiTargetStorageOp()`

`unresolved` is set for a phi source with no constant buffer base (a pointer from memory). With the device address table, an
address that may come from a pointer the program read from memory goes through the table (the caller keeps it global): a range
check against the constant buffer candidates would send it to one of them, or read 0.

### `DeviceAddressTableCbSlot`

The storage buffer slot of the device address table, with a constant buffer slot no program has (NVN banks are 0-17,
`GlobalToStorage.PointerSlotFlag` is 0x20); `tools/xlate/Program.cs` `Translate()` writes it as `table`.

## `tools/xlate/patches/0031-nan-safe-min-max-clamp.patch`

### `SpirvDelegates()`

NaN-safe minimum and maximum. Maxwell FMNMX returns the other operand when one is NaN (and a saturate takes NaN to 0);
`GLSL.std.450` FMin, FMax and FClamp may return either, and AMD's Windows compiler passes the NaN on, so one NaN texel spreads
through lighting and bloom. NMin, NMax and NClamp match FMNMX.

## `tools/xlate/patches/0032-shadow-gather-per-tap-offsets.patch`

### `InsertConstOffsets()`

Depth-compare gathers too. With per-tap offsets (TLD4.PTP) the else branch below adds only tap 0's offset, so a shadow map's four
taps all came from one place (blocky shadow edges); one gather per tap with that tap's offset keeps its compared texel, the
reference value staying in the copied sources.

## `tools/xlate/patches/0033-cas-loop-atomic-read.patch`

### `GenerateAtomicCasLoop()`

Each attempt reads the word with an atomic OR of 0, which returns its current value; a plain load could keep returning a stale
cached copy (seen on AMD), so an invocation that lost the race never matched again and the loop did not end. The read stays inside
the loop: this pass runs on SSA form, and the optimiser's copy propagation takes every value as assigned once, so no local can
carry a value round it.

## `tools/xlate/patches/0034-device-address-twin-writes.patch`

### `GetDeviceAddressPointer()`

The table's layout after this patch: words 3-4 are the device address of a 4 KiB scratch buffer, where a twin write goes when the
page has no twin; the records are four words each: the device address of the buffer the page's accesses use minus its GPU address,
then the same for the page's twin, the pool's imported buffer in guest memory when the first is its VRAM mirror (low words first);
the host never changes a record a page names, so a page entry read at any time gives a whole one. The pointer addresses the 32-bit
word at the address's 4-byte-aligned word. Stores also go to the twin: what the GPU writes into a mirror through the table is not
recorded as a GPU write, so without it the CPU never saw it and a sync of a CPU-written page copied the stale guest page over it
(`runtime/vk/vk_gpa.c`). Atomics do not (patch 0036 changes that): the twin's word may be stale (a counter the GPU reset with a buffer fill
went on counting from its old value in guest memory), and that page's next sync copied the wrong count into the mirror, so culled
instance lists drew garbage for a frame (flickering foliage).

### `GetDeviceAddressPointers()`

`twinPointer` is the guest copy of a mirrored page, else the scratch buffer.

## `tools/xlate/patches/0035-whole-warp-shuffle-inline.patch`

### `RunPass()`

SHFL.IDX over the whole warp (mask 0x1f: clamp 31, no segments) on a 32-lane host is the subgroup shuffle itself, for an index up
to 31, else the lane keeps its value. It is inline, not a call of the general helper (about 55 instructions once inlined): the
tensor lowering (`tools/xlate/AmpereLowering.cs` `Hmma()`) shuffles thousands of times per program, and the driver took minutes over
the inlined helpers.

## `tools/xlate/patches/0036-device-address-twin-atomics.patch`

### `GenerateAtomicMemoryBinary()`

The twin gets the same atomic on guest memory's copy (`GetDeviceAddressPointer()`).

### `GenerateAtomicMemoryCas()`

The same exchange on guest memory's copy, which holds the same word while both are in step.

### `GetDeviceAddressPointer()`

The note of patch 0034 now covers atomics too (`GenerateAtomicMemoryBinary()`, `GenerateAtomicMemoryCas()`): the culling passes
count instances with them into records the CPU rewrites other words of each frame, and with the counts in the mirror alone the
sync of such a page copied the guest's zeros over them (foliage that flickered, went missing or stretched into columns). The twin's
atomic leaves its result unused, so the driver can issue it without a round trip to guest memory. Buffer fills reach the twin at
once (`runtime/vk/vk_exec_xfer.c` `clear_buf()`), so a counter the GPU resets with one counts on from the same value in both.

### `GetStoragePointer()`

`twin` is, for a device address table pointer, the twin `GetDeviceAddressPointers()` gives; null for any other storage.

## `tools/xlate/patches/0037-global-compare-and-swap.patch`

### `Atom()`

ATOM.E.CAS Rd, [Ra], Rb, Rb + 1 (32-bit): the word at the address is replaced by Rb + 1 where it equals Rb, and Rd gets its old
value. `tools/xlate/AmpereLowering.cs` `AtomgCas()` lowers SM86 ATOMG.CAS to it. BcRz 1 and 2 read the compare and the new value as
zero.

## `tools/xlate/patches/0038-texture-size-query-bounds.patch`

### `GenerateTextureQuerySize()`

A 1D, 2D or cube texture has no size component beyond its dimensions; the missing component (depth for 1D, 2D and cube) is 1.

### `TextureQuerySize()`

The GLSL back end (`InstGenMemory.cs`) has the same rule: a 1D, 2D or cube texture has no size component beyond its dimensions.

## `tools/xlate/patches/0039-image-read-without-format.patch`

### `GenerateImageLoad()`

An image declared without a format (`ShaderProperties.GetTextureFormat`) is read with `OpImageRead`, which SPIR-V allows only when
the module declares `StorageImageReadWithoutFormat`; Vulkan 1.3, which the runtime requires, allows that capability on every
device.

## `tools/xlate/patches/0040-size-query-past-the-type-reads-an-array.patch`

### `EmitTxq()`

A size query that reads the component after a 1D or 2D type's dimensions asks for the layer count, so the texture is an array.
That holds for any 1D or 2D type here: the accessor's answer, or the 2D it answers for a handle it has no type for. The game's
particle vertex shaders read only the layer count of such a handle, which their pixel shaders sample as a 2D array, and use it as
the frame count of a flipbook; declared 2D, the binding is a one-layer view and the count reads as 1. A plain texture bound
through an array view still reports one layer. Not handled: a program that samples the same handle as a plain 2D texture before
this query gets an arrayed declaration for that sample (invalid SPIR-V).

## `tools/xlate/patches/0041-cas-loop-attempt-limit.patch`

### `TryGenerateStorageOp()`

The most attempts a storage buffer compare-and-swap loop makes before it gives up. The loop otherwise ends only when its
compare-and-swap succeeds; on a word outside its buffer robust buffer access lets the atomics return anything, so the compare may
never match, and the GPU hangs (device lost). Contention on a word takes about as many attempts as invocations race for it, far
below this. Shared memory loops (`HelperFunctionManager`) stay unbounded: a shared word in range is always settled, and the mesh
programs' byte stores run that loop for every primitive index.

### `CasAttemptsMemoryId`

A per-invocation count of compare-and-swap attempts, for the storage buffer loops of `GlobalToStorage` (`GenerateAtomicCasLoop()`).
Private memory, not a local: that pass runs on SSA form, where copy propagation takes a local as assigned once, so no local can
count round a loop. Made on first use.

## `tools/xlate/patches/0042-forward-goto-exits-as-loop-breaks.patch`

### `Eliminate()`, `EncloseForwardExit()`

`GotoElimination.Eliminate()`, before a goto is moved: a forward goto whose label lies in a block that encloses it, with
no loop between them (`EncloseForwardExit()`), gets everything from the statement of the label's block that holds it up
to the label put in a `do { } while (false)`; an `else` that holds it takes its `if` along, since an `else` must follow
its `if`. The algorithm then meets that loop on the way out (`MoveOutward()`) and does what it does at any loop:
`if (flag) break;` where the goto was, and the goto after the loop, right at the label, where nothing is left to skip.

Without it the goto went out level by level, each level's remaining statements in `if (!flag)`; when an earlier goto's
move had put the label inside an `else`, the goto came back as a loop whose back edge tests the flag, one per branch of a
light loop's switch. The light shaders of the game had 16 such loops each, and a driver's compiler takes a loop whose
back edge it cannot rule out as one that repeats: every value it carries stays live through it. With the patch those
are gone, and the shader holds twice as many loops whose back edge is the constant false, which a compiler drops; the
SPIR-V grows by about 0.6 % (2026-12-02, every shader of the game's pack through both translators). On an RX 6700
under RADV it changes nothing measurable: the compiler already kept the light shaders out of scratch memory at 256
registers, before and after, and the fragment shaders lose 2.5 % of their instructions; frame rates moved within the
spread of two runs in three scenes (2026-12-02). The gain it was written for is on GPUs that spilled those shaders,
older AMD (GCN) and Intel.

- A `break` or `continue` of a loop around the label's block that the new loop would take as its own is routed through
  a flag (patch 0017's `RouteOuterExits()`).
- A loop between the goto and the label is left to the algorithm as before: a `break` there would leave that loop, not
  reach the label.
- A stretch whose last statement is a `return`, a `discard`, a `break` or a `continue` is left as before: the SPIR-V
  generator closes a loop with a branch to its back edge after the last statement whatever it is, and a branch after
  `OpReturn` in one block is invalid (`spirv-val`: 8 of the game's 44,431 shaders, 4 fragment and 4 compute, before
  this rule).
