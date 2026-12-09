;
; Note: shader requires additional functionality:
;       Use native low precision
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
;                                   texture    byte         r/o      T0    t252,space1     1
;                                   texture    byte         r/o      T1    t253,space1     1
;
target datalayout = "e-m:e-p:32:32-i1:32-i8:8-i16:16-i32:32-i64:64-f16:16-f32:32-f64:64-n8:16:32:64"
target triple = "dxil-ms-dx"

%dx.types.Handle = type { i8* }
%dx.types.ResBind = type { i32, i32, i32, i8 }
%dx.types.ResourceProperties = type { i32, i32 }
%dx.types.CBufRet.i32 = type { i32, i32, i32, i32 }
%dx.types.ResRet.f32 = type { float, float, float, float, i32 }
%struct.ByteAddressBuffer = type { i32 }
%UserData = type { [8 x i32] }

define void @main() {
  %1 = call %dx.types.Handle @dx.op.createHandleFromBinding(i32 217, %dx.types.ResBind { i32 0, i32 0, i32 0, i8 2 }, i32 0, i1 false)  ; CreateHandleFromBinding(bind,index,nonUniformIndex)
  %2 = call %dx.types.Handle @dx.op.annotateHandle(i32 216, %dx.types.Handle %1, %dx.types.ResourceProperties { i32 13, i32 32 })  ; AnnotateHandle(res,props)  resource: CBuffer
  %3 = call %dx.types.CBufRet.i32 @dx.op.cbufferLoadLegacy.i32(i32 59, %dx.types.Handle %2, i32 0)  ; CBufferLoadLegacy(handle,regIndex)
  %4 = extractvalue %dx.types.CBufRet.i32 %3, 0
  %5 = extractvalue %dx.types.CBufRet.i32 %3, 1
  %6 = extractvalue %dx.types.CBufRet.i32 %3, 2
  %7 = trunc i32 %4 to i16
  %8 = bitcast i16 %7 to half
  %9 = trunc i32 %5 to i16
  %10 = bitcast i16 %9 to half
  %11 = trunc i32 %6 to i16
  %12 = bitcast i16 %11 to half
  %13 = call half @dx.op.tertiary.f16(i32 46, half %8, half %10, half %12), !dx.precise !12  ; FMad(a,b,c)
  %14 = bitcast half %13 to i16
  %15 = zext i16 %14 to i32
  %16 = lshr i32 %4, 16
  %17 = trunc i32 %16 to i16
  %18 = bitcast i16 %17 to half
  %19 = lshr i32 %5, 16
  %20 = trunc i32 %19 to i16
  %21 = bitcast i16 %20 to half
  %22 = lshr i32 %6, 16
  %23 = trunc i32 %22 to i16
  %24 = bitcast i16 %23 to half
  %25 = call half @dx.op.tertiary.f16(i32 46, half %18, half %21, half %24), !dx.precise !12  ; FMad(a,b,c)
  %26 = bitcast half %25 to i16
  %27 = zext i16 %26 to i32
  %28 = shl i32 %27, 16
  %29 = or i32 %15, %28
  %30 = call %dx.types.CBufRet.i32 @dx.op.cbufferLoadLegacy.i32(i32 59, %dx.types.Handle %2, i32 1)  ; CBufferLoadLegacy(handle,regIndex)
  %31 = extractvalue %dx.types.CBufRet.i32 %30, 0
  %32 = lshr i32 %31, 5
  %33 = shl i32 %32, 2
  %34 = call %dx.types.Handle @dx.op.createHandleFromBinding(i32 217, %dx.types.ResBind { i32 252, i32 252, i32 1, i8 0 }, i32 252, i1 false)  ; CreateHandleFromBinding(bind,index,nonUniformIndex)
  %35 = call %dx.types.Handle @dx.op.annotateHandle(i32 216, %dx.types.Handle %34, %dx.types.ResourceProperties { i32 11, i32 0 })  ; AnnotateHandle(res,props)  resource: ByteAddressBuffer
  %36 = call i32 @dx.op.binary.i32(i32 40, i32 %33, i32 2147483584)  ; UMin(a,b)
  %37 = call %dx.types.ResRet.f32 @dx.op.rawBufferLoad.f32(i32 139, %dx.types.Handle %35, i32 %36, i32 undef, i8 1, i32 4)  ; RawBufferLoad(srv,index,elementOffset,mask,alignment)
  %38 = extractvalue %dx.types.ResRet.f32 %37, 0
  %39 = bitcast float %38 to i32
  %40 = lshr i32 %39, 31
  %41 = icmp ne i32 %40, 0
  %42 = shl i32 %39, 4
  %43 = call i32 @dx.op.binary.i32(i32 40, i32 %39, i32 2097151)  ; UMin(a,b)
  %44 = shl i32 %43, 2
  %45 = call %dx.types.Handle @dx.op.createHandleFromBinding(i32 217, %dx.types.ResBind { i32 253, i32 253, i32 1, i8 0 }, i32 253, i1 false)  ; CreateHandleFromBinding(bind,index,nonUniformIndex)
  %46 = call %dx.types.Handle @dx.op.annotateHandle(i32 216, %dx.types.Handle %45, %dx.types.ResourceProperties { i32 11, i32 0 })  ; AnnotateHandle(res,props)  resource: ByteAddressBuffer
  %47 = call i32 @dx.op.binary.i32(i32 40, i32 %44, i32 2147483584)  ; UMin(a,b)
  %48 = call %dx.types.ResRet.f32 @dx.op.rawBufferLoad.f32(i32 139, %dx.types.Handle %46, i32 %47, i32 undef, i8 1, i32 4)  ; RawBufferLoad(srv,index,elementOffset,mask,alignment)
  %49 = extractvalue %dx.types.ResRet.f32 %48, 0
  %50 = bitcast float %49 to i32
  %51 = select i1 %41, i32 %42, i32 %50
  %52 = call %dx.types.Handle @dx.op.createHandleFromHeap(i32 218, i32 %39, i1 false, i1 false)  ; CreateHandleFromHeap(index,samplerHeap,nonUniformIndex)
  %53 = call %dx.types.Handle @dx.op.annotateHandle(i32 216, %dx.types.Handle %52, %dx.types.ResourceProperties { i32 4107, i32 0 })  ; AnnotateHandle(res,props)  resource: RWByteAddressBuffer
  %54 = call i32 @dx.op.binary.i32(i32 40, i32 %51, i32 2147483584)  ; UMin(a,b)
  call void @dx.op.rawBufferStore.i32(i32 140, %dx.types.Handle %53, i32 %54, i32 undef, i32 %29, i32 undef, i32 undef, i32 undef, i8 1, i32 4)  ; RawBufferStore(uav,index,elementOffset,value0,value1,value2,value3,mask,alignment)
  ret void
}

; Function Attrs: nounwind readnone
declare %dx.types.Handle @dx.op.createHandleFromBinding(i32, %dx.types.ResBind, i32, i1) #0

; Function Attrs: nounwind readnone
declare %dx.types.Handle @dx.op.annotateHandle(i32, %dx.types.Handle, %dx.types.ResourceProperties) #0

; Function Attrs: nounwind readonly
declare %dx.types.CBufRet.i32 @dx.op.cbufferLoadLegacy.i32(i32, %dx.types.Handle, i32) #1

; Function Attrs: nounwind readnone
declare half @dx.op.tertiary.f16(i32, half, half, half) #0

; Function Attrs: nounwind readnone
declare i32 @dx.op.binary.i32(i32, i32, i32) #0

; Function Attrs: nounwind readonly
declare %dx.types.ResRet.f32 @dx.op.rawBufferLoad.f32(i32, %dx.types.Handle, i32, i32, i8, i32) #1

; Function Attrs: nounwind readnone
declare %dx.types.Handle @dx.op.createHandleFromHeap(i32, i32, i1, i1) #0

; Function Attrs: nounwind
declare void @dx.op.rawBufferStore.i32(i32, %dx.types.Handle, i32, i32, i32, i32, i32, i32, i8, i32) #2

attributes #0 = { nounwind readnone }
attributes #1 = { nounwind readonly }
attributes #2 = { nounwind }

!dx.resources = !{!0}
!llvm.ident = !{!6}
!dx.version = !{!7}
!dx.valver = !{!7}
!dx.shaderModel = !{!8}
!dx.entryPoints = !{!9}

!0 = !{!1, null, !4, null}
!1 = !{!2, !3}
!2 = !{i32 0, %struct.ByteAddressBuffer* undef, !"", i32 1, i32 252, i32 1, i32 11, i32 0, null}
!3 = !{i32 1, %struct.ByteAddressBuffer* undef, !"", i32 1, i32 253, i32 1, i32 11, i32 0, null}
!4 = !{!5}
!5 = !{i32 0, %UserData* undef, !"", i32 0, i32 0, i32 1, i32 32, null}
!6 = !{!"larp"}
!7 = !{i32 1, i32 6}
!8 = !{!"cs", i32 6, i32 6}
!9 = !{void ()* @main, !"main", null, !0, !10}
!10 = !{i32 0, i64 1082130480, i32 4, !11}
!11 = !{i32 1, i32 1, i32 1}
!12 = !{i32 1}
