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
  %7 = extractvalue %dx.types.CBufRet.i32 %3, 3
  %8 = call %dx.types.Handle @dx.op.createHandleFromHeap(i32 218, i32 1, i1 false, i1 false)  ; CreateHandleFromHeap(index,samplerHeap,nonUniformIndex)
  %9 = call %dx.types.Handle @dx.op.annotateHandle(i32 216, %dx.types.Handle %8, %dx.types.ResourceProperties { i32 5, i32 1033 })  ; AnnotateHandle(res,props)  resource: TextureCube<4xF32>
  %10 = call %dx.types.Handle @dx.op.createHandleFromBinding(i32 217, %dx.types.ResBind { i32 0, i32 0, i32 0, i8 3 }, i32 0, i1 false)  ; CreateHandleFromBinding(bind,index,nonUniformIndex)
  %11 = call %dx.types.Handle @dx.op.annotateHandle(i32 216, %dx.types.Handle %10, %dx.types.ResourceProperties { i32 14, i32 0 })  ; AnnotateHandle(res,props)  resource: SamplerState
  %12 = bitcast i32 %4 to float
  %13 = bitcast i32 %5 to float
  %14 = bitcast i32 %6 to float
  %15 = fmul float %12, 2.000000e+00
  %16 = fsub float %15, 3.000000e+00
  %17 = fmul float %13, 2.000000e+00
  %18 = fsub float %17, 3.000000e+00
  %19 = fsub float -0.000000e+00, %16
  %20 = fsub float -0.000000e+00, %18
  %21 = fptoui float %14 to i32
  %22 = icmp eq i32 %21, 1
  %23 = select i1 %22, float -1.000000e+00, float 1.000000e+00
  %24 = icmp eq i32 %21, 2
  %25 = select i1 %24, float %16, float %23
  %26 = icmp eq i32 %21, 3
  %27 = select i1 %26, float %16, float %25
  %28 = icmp eq i32 %21, 4
  %29 = select i1 %28, float %16, float %27
  %30 = icmp eq i32 %21, 5
  %31 = select i1 %30, float %19, float %29
  %32 = select i1 %24, float 1.000000e+00, float %20
  %33 = select i1 %26, float -1.000000e+00, float %32
  %34 = select i1 %28, float %20, float %33
  %35 = select i1 %30, float %20, float %34
  %36 = select i1 %22, float %16, float %19
  %37 = select i1 %24, float %18, float %36
  %38 = select i1 %26, float %20, float %37
  %39 = select i1 %28, float 1.000000e+00, float %38
  %40 = select i1 %30, float -1.000000e+00, float %39
  %41 = bitcast i32 %7 to float
  %42 = call %dx.types.ResRet.f32 @dx.op.sampleLevel.f32(i32 62, %dx.types.Handle %9, %dx.types.Handle %11, float %31, float %35, float %40, float undef, i32 undef, i32 undef, i32 undef, float %41)  ; SampleLevel(srv,sampler,coord0,coord1,coord2,coord3,offset0,offset1,offset2,LOD)
  %43 = extractvalue %dx.types.ResRet.f32 %42, 0
  %44 = bitcast float %43 to i32
  %45 = call %dx.types.CBufRet.i32 @dx.op.cbufferLoadLegacy.i32(i32 59, %dx.types.Handle %2, i32 1)  ; CBufferLoadLegacy(handle,regIndex)
  %46 = extractvalue %dx.types.CBufRet.i32 %45, 0
  %47 = lshr i32 %46, 5
  %48 = shl i32 %47, 2
  %49 = call %dx.types.Handle @dx.op.createHandleFromBinding(i32 217, %dx.types.ResBind { i32 252, i32 252, i32 1, i8 0 }, i32 252, i1 false)  ; CreateHandleFromBinding(bind,index,nonUniformIndex)
  %50 = call %dx.types.Handle @dx.op.annotateHandle(i32 216, %dx.types.Handle %49, %dx.types.ResourceProperties { i32 11, i32 0 })  ; AnnotateHandle(res,props)  resource: ByteAddressBuffer
  %51 = call i32 @dx.op.binary.i32(i32 40, i32 %48, i32 2147483584)  ; UMin(a,b)
  %52 = call %dx.types.ResRet.f32 @dx.op.rawBufferLoad.f32(i32 139, %dx.types.Handle %50, i32 %51, i32 undef, i8 1, i32 4)  ; RawBufferLoad(srv,index,elementOffset,mask,alignment)
  %53 = extractvalue %dx.types.ResRet.f32 %52, 0
  %54 = bitcast float %53 to i32
  %55 = lshr i32 %54, 31
  %56 = icmp ne i32 %55, 0
  %57 = shl i32 %54, 4
  %58 = call i32 @dx.op.binary.i32(i32 40, i32 %54, i32 2097151)  ; UMin(a,b)
  %59 = shl i32 %58, 2
  %60 = call %dx.types.Handle @dx.op.createHandleFromBinding(i32 217, %dx.types.ResBind { i32 253, i32 253, i32 1, i8 0 }, i32 253, i1 false)  ; CreateHandleFromBinding(bind,index,nonUniformIndex)
  %61 = call %dx.types.Handle @dx.op.annotateHandle(i32 216, %dx.types.Handle %60, %dx.types.ResourceProperties { i32 11, i32 0 })  ; AnnotateHandle(res,props)  resource: ByteAddressBuffer
  %62 = call i32 @dx.op.binary.i32(i32 40, i32 %59, i32 2147483584)  ; UMin(a,b)
  %63 = call %dx.types.ResRet.f32 @dx.op.rawBufferLoad.f32(i32 139, %dx.types.Handle %61, i32 %62, i32 undef, i8 1, i32 4)  ; RawBufferLoad(srv,index,elementOffset,mask,alignment)
  %64 = extractvalue %dx.types.ResRet.f32 %63, 0
  %65 = bitcast float %64 to i32
  %66 = select i1 %56, i32 %57, i32 %65
  %67 = call %dx.types.Handle @dx.op.createHandleFromHeap(i32 218, i32 %54, i1 false, i1 false)  ; CreateHandleFromHeap(index,samplerHeap,nonUniformIndex)
  %68 = call %dx.types.Handle @dx.op.annotateHandle(i32 216, %dx.types.Handle %67, %dx.types.ResourceProperties { i32 4107, i32 0 })  ; AnnotateHandle(res,props)  resource: RWByteAddressBuffer
  %69 = call i32 @dx.op.binary.i32(i32 40, i32 %66, i32 2147483584)  ; UMin(a,b)
  call void @dx.op.rawBufferStore.i32(i32 140, %dx.types.Handle %68, i32 %69, i32 undef, i32 %44, i32 undef, i32 undef, i32 undef, i8 1, i32 4)  ; RawBufferStore(uav,index,elementOffset,value0,value1,value2,value3,mask,alignment)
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
