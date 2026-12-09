;
; Note: shader requires additional functionality:
;       Wave level operations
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
; NumThreads=(32,1,1)
; WaveSize=32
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
target datalayout = "e-m:e-p:32:32-i1:32-i8:32-i16:32-i32:32-i64:64-f16:32-f32:32-f64:64-n8:16:32:64"
target triple = "dxil-ms-dx"

%dx.types.Handle = type { i8* }
%dx.types.ResBind = type { i32, i32, i32, i8 }
%dx.types.ResourceProperties = type { i32, i32 }
%dx.types.CBufRet.i32 = type { i32, i32, i32, i32 }
%dx.types.ResRet.f32 = type { float, float, float, float, i32 }
%struct.ByteAddressBuffer = type { i32 }
%UserData = type { [8 x i32] }

define void @main() {
  %1 = call i32 @dx.op.waveGetLaneIndex(i32 111)  ; WaveGetLaneIndex()
  %2 = add i32 %1, 32
  %3 = call %dx.types.Handle @dx.op.createHandleFromBinding(i32 217, %dx.types.ResBind { i32 0, i32 0, i32 0, i8 2 }, i32 0, i1 false)  ; CreateHandleFromBinding(bind,index,nonUniformIndex)
  %4 = call %dx.types.Handle @dx.op.annotateHandle(i32 216, %dx.types.Handle %3, %dx.types.ResourceProperties { i32 13, i32 32 })  ; AnnotateHandle(res,props)  resource: CBuffer
  %5 = call %dx.types.CBufRet.i32 @dx.op.cbufferLoadLegacy.i32(i32 59, %dx.types.Handle %4, i32 0)  ; CBufferLoadLegacy(handle,regIndex)
  %6 = extractvalue %dx.types.CBufRet.i32 %5, 0
  %7 = extractvalue %dx.types.CBufRet.i32 %5, 1
  %8 = extractvalue %dx.types.CBufRet.i32 %5, 2
  %9 = and i32 %1, 31
  %10 = and i32 %2, 31
  %11 = shl i32 1, %9
  %12 = shl i32 1, %10
  %13 = sub i32 %11, 1
  %14 = sub i32 %12, 1
  %15 = icmp uge i32 %1, 32
  %16 = icmp uge i32 %2, 32
  %17 = select i1 %15, i32 -1, i32 %13
  %18 = select i1 %16, i32 -1, i32 %14
  %19 = call i32 @dx.op.unaryBits.i32(i32 31, i32 %17)  ; Countbits(value)
  %20 = call i32 @dx.op.unaryBits.i32(i32 31, i32 %18)  ; Countbits(value)
  %21 = sub i32 %1, 32
  %22 = sub i32 %2, 32
  %23 = icmp ult i32 %1, 32
  %24 = icmp ult i32 %2, 32
  %25 = select i1 %23, i32 0, i32 %21
  %26 = select i1 %24, i32 0, i32 %22
  %27 = and i32 %25, 31
  %28 = and i32 %26, 31
  %29 = shl i32 1, %27
  %30 = shl i32 1, %28
  %31 = sub i32 %29, 1
  %32 = sub i32 %30, 1
  %33 = icmp uge i32 %25, 32
  %34 = icmp uge i32 %26, 32
  %35 = select i1 %33, i32 -1, i32 %31
  %36 = select i1 %34, i32 -1, i32 %32
  %37 = call i32 @dx.op.unaryBits.i32(i32 31, i32 %35)  ; Countbits(value)
  %38 = call i32 @dx.op.unaryBits.i32(i32 31, i32 %36)  ; Countbits(value)
  %39 = add i32 %37, %19
  %40 = add i32 %38, %20
  %41 = lshr i32 %39, 5
  %42 = lshr i32 %40, 5
  %43 = shl i32 %41, 31
  %44 = shl i32 %42, 31
  %45 = xor i32 %43, %6
  %46 = xor i32 %44, %6
  %47 = xor i32 %43, %8
  %48 = xor i32 %44, %8
  %49 = bitcast i32 %45 to float
  %50 = bitcast i32 %46 to float
  %51 = bitcast i32 %7 to float
  %52 = bitcast i32 %47 to float
  %53 = bitcast i32 %48 to float
  %54 = call float @dx.op.tertiary.f32(i32 46, float %49, float %51, float %52), !dx.precise !13  ; FMad(a,b,c)
  %55 = call float @dx.op.tertiary.f32(i32 46, float %50, float %51, float %53), !dx.precise !13  ; FMad(a,b,c)
  %56 = bitcast float %54 to i32
  %57 = bitcast float %55 to i32
  %58 = shl i32 %39, 2
  %59 = shl i32 %40, 2
  %60 = call %dx.types.CBufRet.i32 @dx.op.cbufferLoadLegacy.i32(i32 59, %dx.types.Handle %4, i32 1)  ; CBufferLoadLegacy(handle,regIndex)
  %61 = extractvalue %dx.types.CBufRet.i32 %60, 0
  %62 = lshr i32 %61, 5
  %63 = shl i32 %62, 2
  %64 = call %dx.types.Handle @dx.op.createHandleFromBinding(i32 217, %dx.types.ResBind { i32 252, i32 252, i32 1, i8 0 }, i32 252, i1 false)  ; CreateHandleFromBinding(bind,index,nonUniformIndex)
  %65 = call %dx.types.Handle @dx.op.annotateHandle(i32 216, %dx.types.Handle %64, %dx.types.ResourceProperties { i32 11, i32 0 })  ; AnnotateHandle(res,props)  resource: ByteAddressBuffer
  %66 = call i32 @dx.op.binary.i32(i32 40, i32 %63, i32 2147483584)  ; UMin(a,b)
  %67 = call %dx.types.ResRet.f32 @dx.op.rawBufferLoad.f32(i32 139, %dx.types.Handle %65, i32 %66, i32 undef, i8 1, i32 4)  ; RawBufferLoad(srv,index,elementOffset,mask,alignment)
  %68 = extractvalue %dx.types.ResRet.f32 %67, 0
  %69 = bitcast float %68 to i32
  %70 = lshr i32 %69, 31
  %71 = icmp ne i32 %70, 0
  %72 = shl i32 %69, 4
  %73 = call i32 @dx.op.binary.i32(i32 40, i32 %69, i32 2097151)  ; UMin(a,b)
  %74 = shl i32 %73, 2
  %75 = call %dx.types.Handle @dx.op.createHandleFromBinding(i32 217, %dx.types.ResBind { i32 253, i32 253, i32 1, i8 0 }, i32 253, i1 false)  ; CreateHandleFromBinding(bind,index,nonUniformIndex)
  %76 = call %dx.types.Handle @dx.op.annotateHandle(i32 216, %dx.types.Handle %75, %dx.types.ResourceProperties { i32 11, i32 0 })  ; AnnotateHandle(res,props)  resource: ByteAddressBuffer
  %77 = call i32 @dx.op.binary.i32(i32 40, i32 %74, i32 2147483584)  ; UMin(a,b)
  %78 = call %dx.types.ResRet.f32 @dx.op.rawBufferLoad.f32(i32 139, %dx.types.Handle %76, i32 %77, i32 undef, i8 1, i32 4)  ; RawBufferLoad(srv,index,elementOffset,mask,alignment)
  %79 = extractvalue %dx.types.ResRet.f32 %78, 0
  %80 = bitcast float %79 to i32
  %81 = select i1 %71, i32 %72, i32 %80
  %82 = add i32 %58, %81
  %83 = add i32 %59, %81
  %84 = icmp ult i32 %82, %81
  %85 = icmp ult i32 %83, %81
  %86 = select i1 %84, i32 %58, i32 %82
  %87 = select i1 %85, i32 %59, i32 %83
  %88 = call %dx.types.Handle @dx.op.createHandleFromHeap(i32 218, i32 %69, i1 false, i1 false)  ; CreateHandleFromHeap(index,samplerHeap,nonUniformIndex)
  %89 = call %dx.types.Handle @dx.op.annotateHandle(i32 216, %dx.types.Handle %88, %dx.types.ResourceProperties { i32 4107, i32 0 })  ; AnnotateHandle(res,props)  resource: RWByteAddressBuffer
  %90 = call i32 @dx.op.binary.i32(i32 40, i32 %86, i32 2147483584)  ; UMin(a,b)
  %91 = call i32 @dx.op.binary.i32(i32 40, i32 %87, i32 2147483584)  ; UMin(a,b)
  call void @dx.op.rawBufferStore.i32(i32 140, %dx.types.Handle %89, i32 %90, i32 undef, i32 %56, i32 undef, i32 undef, i32 undef, i8 1, i32 4)  ; RawBufferStore(uav,index,elementOffset,value0,value1,value2,value3,mask,alignment)
  call void @dx.op.rawBufferStore.i32(i32 140, %dx.types.Handle %89, i32 %91, i32 undef, i32 %57, i32 undef, i32 undef, i32 undef, i8 1, i32 4)  ; RawBufferStore(uav,index,elementOffset,value0,value1,value2,value3,mask,alignment)
  ret void
}

; Function Attrs: nounwind readonly
declare i32 @dx.op.waveGetLaneIndex(i32) #0

; Function Attrs: nounwind readnone
declare %dx.types.Handle @dx.op.createHandleFromBinding(i32, %dx.types.ResBind, i32, i1) #1

; Function Attrs: nounwind readnone
declare %dx.types.Handle @dx.op.annotateHandle(i32, %dx.types.Handle, %dx.types.ResourceProperties) #1

; Function Attrs: nounwind readonly
declare %dx.types.CBufRet.i32 @dx.op.cbufferLoadLegacy.i32(i32, %dx.types.Handle, i32) #0

; Function Attrs: nounwind readnone
declare i32 @dx.op.unaryBits.i32(i32, i32) #1

; Function Attrs: nounwind readnone
declare float @dx.op.tertiary.f32(i32, float, float, float) #1

; Function Attrs: nounwind readnone
declare i32 @dx.op.binary.i32(i32, i32, i32) #1

; Function Attrs: nounwind readonly
declare %dx.types.ResRet.f32 @dx.op.rawBufferLoad.f32(i32, %dx.types.Handle, i32, i32, i8, i32) #0

; Function Attrs: nounwind readnone
declare %dx.types.Handle @dx.op.createHandleFromHeap(i32, i32, i1, i1) #1

; Function Attrs: nounwind
declare void @dx.op.rawBufferStore.i32(i32, %dx.types.Handle, i32, i32, i32, i32, i32, i32, i8, i32) #2

attributes #0 = { nounwind readonly }
attributes #1 = { nounwind readnone }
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
!10 = !{i32 0, i64 1074266128, i32 4, !11, i32 11, !12}
!11 = !{i32 32, i32 1, i32 1}
!12 = !{i32 32}
!13 = !{i32 1}
