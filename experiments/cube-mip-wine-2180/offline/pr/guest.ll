;
; Note: shader requires additional functionality:
;       Resource descriptor heap indexing
;
;
; Input signature:
;
; Name                 Index   Mask Register SysValue  Format   Used
; -------------------- ----- ------ -------- -------- ------- ------
; no parameters
;
; Output signature:
;
; Name                 Index   Mask Register SysValue  Format   Used
; -------------------- ----- ------ -------- -------- ------- ------
; no parameters
; shader hash: 00000000000000000000000000000000
;
; Pipeline Runtime Information:
;
;PSVRuntimeInfo:
; Compute Shader
; NumThreads=(1,1,1)
; MinimumExpectedWaveLaneCount: 0
; MaximumExpectedWaveLaneCount: 4294967295
; UsesViewID: false
; SigInputElements: 0
; SigOutputElements: 0
; SigPatchConstOrPrimElements: 0
; SigInputVectors: 0
; SigOutputVectors[0]: 0
; SigOutputVectors[1]: 0
; SigOutputVectors[2]: 0
; SigOutputVectors[3]: 0
;
;
; Buffer Definitions:
;
; cbuffer
; {
;
;   [32 x i8] (type annotation not present)
;
; }
;
;
; Resource Bindings:
;
; Name                                 Type  Format         Dim      ID      HLSL Bind  Count
; ------------------------------ ---------- ------- ----------- ------- -------------- ------
;                                   cbuffer      NA          NA     CB0            cb0     1
;                                   sampler      NA          NA      S0             s0     1
;                                   texture    byte         r/o      T0    t252,space1     1
;                                   texture    byte         r/o      T1    t253,space1     1
;
target datalayout = "e-m:e-p:32:32-i1:32-i8:32-i16:32-i32:32-i64:64-f16:32-f32:32-f64:64-n8:16:32:64"
target triple = "dxil-ms-dx"

%dx.types.Handle = type { i8* }
%dx.types.ResBind = type { i32, i32, i32, i8 }
%dx.types.ResourceProperties = type { i32, i32 }
%dx.types.CBufRet.i32 = type { i32, i32, i32, i32 }
%dx.types.ResRet.f32 = type { float, float, float, float, i32 }
%struct.ByteAddressBuffer = type { i32 }
%UserData = type { [8 x i32] }
%struct.SamplerState = type { i32 }

define void @main() {
  %1 = call %dx.types.Handle @dx.op.createHandleFromBinding(i32 217, %dx.types.ResBind { i32 0, i32 0, i32 0, i8 2 }, i32 0, i1 false)  ; CreateHandleFromBinding(bind,index,nonUniformIndex)
  %2 = call %dx.types.Handle @dx.op.annotateHandle(i32 216, %dx.types.Handle %1, %dx.types.ResourceProperties { i32 13, i32 32 })  ; AnnotateHandle(res,props)  resource: CBuffer
  %3 = call %dx.types.CBufRet.i32 @dx.op.cbufferLoadLegacy.i32(i32 59, %dx.types.Handle %2, i32 0)  ; CBufferLoadLegacy(handle,regIndex)
  %4 = extractvalue %dx.types.CBufRet.i32 %3, 0
  %5 = extractvalue %dx.types.CBufRet.i32 %3, 1
  %6 = extractvalue %dx.types.CBufRet.i32 %3, 2
  %7 = call %dx.types.Handle @dx.op.createHandleFromHeap(i32 218, i32 1, i1 false, i1 false)  ; CreateHandleFromHeap(index,samplerHeap,nonUniformIndex)
  %8 = call %dx.types.Handle @dx.op.annotateHandle(i32 216, %dx.types.Handle %7, %dx.types.ResourceProperties { i32 5, i32 1033 })  ; AnnotateHandle(res,props)  resource: TextureCube<4xF32>
  %9 = call %dx.types.Handle @dx.op.createHandleFromBinding(i32 217, %dx.types.ResBind { i32 0, i32 0, i32 0, i8 3 }, i32 0, i1 false)  ; CreateHandleFromBinding(bind,index,nonUniformIndex)
  %10 = call %dx.types.Handle @dx.op.annotateHandle(i32 216, %dx.types.Handle %9, %dx.types.ResourceProperties { i32 14, i32 0 })  ; AnnotateHandle(res,props)  resource: SamplerState
  %11 = bitcast i32 %4 to float
  %12 = bitcast i32 %5 to float
  %13 = bitcast i32 %6 to float
  %14 = fmul float %11, 2.000000e+00
  %15 = fsub float %14, 3.000000e+00
  %16 = fmul float %12, 2.000000e+00
  %17 = fsub float %16, 3.000000e+00
  %18 = fsub float -0.000000e+00, %15
  %19 = fsub float -0.000000e+00, %17
  %20 = fptoui float %13 to i32
  %21 = icmp eq i32 %20, 1
  %22 = select i1 %21, float -1.000000e+00, float 1.000000e+00
  %23 = icmp eq i32 %20, 2
  %24 = select i1 %23, float %15, float %22
  %25 = icmp eq i32 %20, 3
  %26 = select i1 %25, float %15, float %24
  %27 = icmp eq i32 %20, 4
  %28 = select i1 %27, float %15, float %26
  %29 = icmp eq i32 %20, 5
  %30 = select i1 %29, float %18, float %28
  %31 = select i1 %23, float 1.000000e+00, float %19
  %32 = select i1 %25, float -1.000000e+00, float %31
  %33 = select i1 %27, float %19, float %32
  %34 = select i1 %29, float %19, float %33
  %35 = select i1 %21, float %15, float %18
  %36 = select i1 %23, float %17, float %35
  %37 = select i1 %25, float %19, float %36
  %38 = select i1 %27, float 1.000000e+00, float %37
  %39 = select i1 %29, float -1.000000e+00, float %38
  %40 = call %dx.types.ResRet.f32 @dx.op.sampleLevel.f32(i32 62, %dx.types.Handle %8, %dx.types.Handle %10, float %30, float %34, float %39, float undef, i32 undef, i32 undef, i32 undef, float 0.000000e+00)  ; SampleLevel(srv,sampler,coord0,coord1,coord2,coord3,offset0,offset1,offset2,LOD)
  %41 = extractvalue %dx.types.ResRet.f32 %40, 0
  %42 = bitcast float %41 to i32
  %43 = call %dx.types.CBufRet.i32 @dx.op.cbufferLoadLegacy.i32(i32 59, %dx.types.Handle %2, i32 1)  ; CBufferLoadLegacy(handle,regIndex)
  %44 = extractvalue %dx.types.CBufRet.i32 %43, 0
  %45 = lshr i32 %44, 5
  %46 = shl i32 %45, 2
  %47 = call %dx.types.Handle @dx.op.createHandleFromBinding(i32 217, %dx.types.ResBind { i32 252, i32 252, i32 1, i8 0 }, i32 252, i1 false)  ; CreateHandleFromBinding(bind,index,nonUniformIndex)
  %48 = call %dx.types.Handle @dx.op.annotateHandle(i32 216, %dx.types.Handle %47, %dx.types.ResourceProperties { i32 11, i32 0 })  ; AnnotateHandle(res,props)  resource: ByteAddressBuffer
  %49 = call i32 @dx.op.binary.i32(i32 40, i32 %46, i32 2147483584)  ; UMin(a,b)
  %50 = call %dx.types.ResRet.f32 @dx.op.rawBufferLoad.f32(i32 139, %dx.types.Handle %48, i32 %49, i32 undef, i8 1, i32 4)  ; RawBufferLoad(srv,index,elementOffset,mask,alignment)
  %51 = extractvalue %dx.types.ResRet.f32 %50, 0
  %52 = bitcast float %51 to i32
  %53 = lshr i32 %52, 31
  %54 = icmp ne i32 %53, 0
  %55 = shl i32 %52, 4
  %56 = call i32 @dx.op.binary.i32(i32 40, i32 %52, i32 2097151)  ; UMin(a,b)
  %57 = shl i32 %56, 2
  %58 = call %dx.types.Handle @dx.op.createHandleFromBinding(i32 217, %dx.types.ResBind { i32 253, i32 253, i32 1, i8 0 }, i32 253, i1 false)  ; CreateHandleFromBinding(bind,index,nonUniformIndex)
  %59 = call %dx.types.Handle @dx.op.annotateHandle(i32 216, %dx.types.Handle %58, %dx.types.ResourceProperties { i32 11, i32 0 })  ; AnnotateHandle(res,props)  resource: ByteAddressBuffer
  %60 = call i32 @dx.op.binary.i32(i32 40, i32 %57, i32 2147483584)  ; UMin(a,b)
  %61 = call %dx.types.ResRet.f32 @dx.op.rawBufferLoad.f32(i32 139, %dx.types.Handle %59, i32 %60, i32 undef, i8 1, i32 4)  ; RawBufferLoad(srv,index,elementOffset,mask,alignment)
  %62 = extractvalue %dx.types.ResRet.f32 %61, 0
  %63 = bitcast float %62 to i32
  %64 = select i1 %54, i32 %55, i32 %63
  %65 = call %dx.types.Handle @dx.op.createHandleFromHeap(i32 218, i32 %52, i1 false, i1 false)  ; CreateHandleFromHeap(index,samplerHeap,nonUniformIndex)
  %66 = call %dx.types.Handle @dx.op.annotateHandle(i32 216, %dx.types.Handle %65, %dx.types.ResourceProperties { i32 4107, i32 0 })  ; AnnotateHandle(res,props)  resource: RWByteAddressBuffer
  %67 = call i32 @dx.op.binary.i32(i32 40, i32 %64, i32 2147483584)  ; UMin(a,b)
  call void @dx.op.rawBufferStore.i32(i32 140, %dx.types.Handle %66, i32 %67, i32 undef, i32 %42, i32 undef, i32 undef, i32 undef, i8 1, i32 4)  ; RawBufferStore(uav,index,elementOffset,value0,value1,value2,value3,mask,alignment)
  ret void
}

; Function Attrs: nounwind readnone
declare %dx.types.Handle @dx.op.createHandleFromBinding(i32, %dx.types.ResBind, i32, i1) #0

; Function Attrs: nounwind readnone
declare %dx.types.Handle @dx.op.annotateHandle(i32, %dx.types.Handle, %dx.types.ResourceProperties) #0

; Function Attrs: nounwind readonly
declare %dx.types.CBufRet.i32 @dx.op.cbufferLoadLegacy.i32(i32, %dx.types.Handle, i32) #1

; Function Attrs: nounwind readnone
declare %dx.types.Handle @dx.op.createHandleFromHeap(i32, i32, i1, i1) #0

; Function Attrs: nounwind readonly
declare %dx.types.ResRet.f32 @dx.op.sampleLevel.f32(i32, %dx.types.Handle, %dx.types.Handle, float, float, float, float, i32, i32, i32, float) #1

; Function Attrs: nounwind readnone
declare i32 @dx.op.binary.i32(i32, i32, i32) #0

; Function Attrs: nounwind readonly
declare %dx.types.ResRet.f32 @dx.op.rawBufferLoad.f32(i32, %dx.types.Handle, i32, i32, i8, i32) #1

; Function Attrs: nounwind
declare void @dx.op.rawBufferStore.i32(i32, %dx.types.Handle, i32, i32, i32, i32, i32, i32, i8, i32) #2

attributes #0 = { nounwind readnone }
attributes #1 = { nounwind readonly }
attributes #2 = { nounwind }

!dx.resources = !{!0}
!llvm.ident = !{!8}
!dx.version = !{!9}
!dx.valver = !{!9}
!dx.shaderModel = !{!10}
!dx.entryPoints = !{!11}

!0 = !{!1, null, !4, !6}
!1 = !{!2, !3}
!2 = !{i32 0, %struct.ByteAddressBuffer* undef, !"", i32 1, i32 252, i32 1, i32 11, i32 0, null}
!3 = !{i32 1, %struct.ByteAddressBuffer* undef, !"", i32 1, i32 253, i32 1, i32 11, i32 0, null}
!4 = !{!5}
!5 = !{i32 0, %UserData* undef, !"", i32 0, i32 0, i32 1, i32 32, null}
!6 = !{!7}
!7 = !{i32 0, %struct.SamplerState* undef, !"", i32 0, i32 0, i32 1, i32 0, null}
!8 = !{!"larp"}
!9 = !{i32 1, i32 6}
!10 = !{!"cs", i32 6, i32 6}
!11 = !{void ()* @main, !"main", null, !0, !12}
!12 = !{i32 0, i64 1073741840, i32 4, !13}
!13 = !{i32 1, i32 1, i32 1}
