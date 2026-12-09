/* A single-dispatch Vulkan readback for the standard shader-fma extension. */
#include <inttypes.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <vulkan/vulkan.h>

static void vk_check(VkResult status, const char *call)
{
    if (status != VK_SUCCESS) {
        fprintf(stderr, "%s returned %d\n", call, status);
        exit(EXIT_FAILURE);
    }
}

#define VK(call) vk_check((call), #call)

static void require(int condition, const char *message)
{
    if (!condition) {
        fprintf(stderr, "%s\n", message);
        exit(EXIT_FAILURE);
    }
}

static VkShaderModule load_module(VkDevice device, const char *path)
{
    FILE *file = fopen(path, "rb");
    require(file != NULL, "cannot open SPIR-V");
    require(fseek(file, 0, SEEK_END) == 0, "cannot seek SPIR-V");
    long size = ftell(file);
    require(size > 0 && size % 4 == 0 && size <= 64 * 1024, "unexpected SPIR-V size");
    rewind(file);
    uint32_t *code = malloc((size_t)size);
    require(code != NULL, "cannot allocate SPIR-V buffer");
    require(fread(code, 1, (size_t)size, file) == (size_t)size, "short SPIR-V read");
    fclose(file);
    VkShaderModuleCreateInfo info = {
        .sType = VK_STRUCTURE_TYPE_SHADER_MODULE_CREATE_INFO, .codeSize = (size_t)size, .pCode = code,
    };
    VkShaderModule shader;
    VK(vkCreateShaderModule(device, &info, NULL, &shader));
    free(code);
    return shader;
}

int main(int argc, char **argv)
{
    require(argc == 3, "usage: vk_probe SPIR-V INPUTS");
    FILE *input = fopen(argv[2], "r");
    require(input != NULL, "cannot open inputs");
    uint32_t rows[256][6] = {0};
    unsigned count = 0;
    int fields = 0;
    while (count < 256 &&
           (fields = fscanf(input, "%" SCNx32 " %" SCNx32 " %" SCNx32,
                            &rows[count][0], &rows[count][1], &rows[count][2])) == 3) {
        ++count;
    }
    require(count > 0 && count < 256 && fields == EOF, "unexpected input rows");
    fclose(input);

    const VkApplicationInfo app = {
        .sType = VK_STRUCTURE_TYPE_APPLICATION_INFO,
        .pApplicationName = "Shader FMA numeric probe",
        .apiVersion = VK_API_VERSION_1_2,
    };
    const VkInstanceCreateInfo instance_info = {
        .sType = VK_STRUCTURE_TYPE_INSTANCE_CREATE_INFO, .pApplicationInfo = &app,
    };
    VkInstance instance;
    VK(vkCreateInstance(&instance_info, NULL, &instance));
    uint32_t physical_count = 0;
    VK(vkEnumeratePhysicalDevices(instance, &physical_count, NULL));
    require(physical_count == 1, "select exactly one Vulkan physical device for this probe");
    VkPhysicalDevice physical;
    VK(vkEnumeratePhysicalDevices(instance, &physical_count, &physical));
    VkPhysicalDeviceProperties properties;
    vkGetPhysicalDeviceProperties(physical, &properties);
    VkPhysicalDeviceShaderFmaFeaturesKHR supported = {
        .sType = VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_SHADER_FMA_FEATURES_KHR,
    };
    VkPhysicalDeviceFeatures2 features = {
        .sType = VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_FEATURES_2, .pNext = &supported,
    };
    vkGetPhysicalDeviceFeatures2(physical, &features);
    require(supported.shaderFmaFloat32, "device lacks shaderFmaFloat32");
    fprintf(stderr, "Device %04x:%04x %s, shaderFmaFloat32 enabled for this process\n",
            properties.vendorID, properties.deviceID, properties.deviceName);

    VkQueueFamilyProperties families[32];
    uint32_t family_count = 32;
    vkGetPhysicalDeviceQueueFamilyProperties(physical, &family_count, families);
    uint32_t family = 0;
    while (family < family_count && !(families[family].queueFlags & VK_QUEUE_COMPUTE_BIT)) {
        ++family;
    }
    require(family < family_count, "no compute queue");

    const float priority = 1;
    const VkDeviceQueueCreateInfo queue_info = {
        .sType = VK_STRUCTURE_TYPE_DEVICE_QUEUE_CREATE_INFO, .queueFamilyIndex = family,
        .queueCount = 1, .pQueuePriorities = &priority,
    };
    const VkPhysicalDeviceShaderFmaFeaturesKHR enable = {
        .sType = VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_SHADER_FMA_FEATURES_KHR, .shaderFmaFloat32 = VK_TRUE,
    };
    const char *extension = VK_KHR_SHADER_FMA_EXTENSION_NAME;
    const VkDeviceCreateInfo device_info = {
        .sType = VK_STRUCTURE_TYPE_DEVICE_CREATE_INFO, .pNext = &enable,
        .queueCreateInfoCount = 1, .pQueueCreateInfos = &queue_info,
        .enabledExtensionCount = 1, .ppEnabledExtensionNames = &extension,
    };
    VkDevice device;
    VK(vkCreateDevice(physical, &device_info, NULL, &device));
    VkQueue queue;
    vkGetDeviceQueue(device, family, 0, &queue);

    const VkDeviceSize bytes = sizeof(rows[0]) * count;
    const VkBufferCreateInfo buffer_info = {
        .sType = VK_STRUCTURE_TYPE_BUFFER_CREATE_INFO, .size = bytes,
        .usage = VK_BUFFER_USAGE_STORAGE_BUFFER_BIT, .sharingMode = VK_SHARING_MODE_EXCLUSIVE,
    };
    VkBuffer buffer;
    VK(vkCreateBuffer(device, &buffer_info, NULL, &buffer));
    VkMemoryRequirements requirements;
    vkGetBufferMemoryRequirements(device, buffer, &requirements);
    VkPhysicalDeviceMemoryProperties storage;
    vkGetPhysicalDeviceMemoryProperties(physical, &storage);
    const VkMemoryPropertyFlags flags = VK_MEMORY_PROPERTY_HOST_VISIBLE_BIT | VK_MEMORY_PROPERTY_HOST_COHERENT_BIT;
    uint32_t memory_type = 0;
    while (memory_type < storage.memoryTypeCount &&
           (!(requirements.memoryTypeBits & (1u << memory_type)) ||
            (storage.memoryTypes[memory_type].propertyFlags & flags) != flags)) {
        ++memory_type;
    }
    require(memory_type < storage.memoryTypeCount, "no host-coherent memory");
    const VkMemoryAllocateInfo memory_info = {
        .sType = VK_STRUCTURE_TYPE_MEMORY_ALLOCATE_INFO,
        .allocationSize = requirements.size, .memoryTypeIndex = memory_type,
    };
    VkDeviceMemory memory;
    VK(vkAllocateMemory(device, &memory_info, NULL, &memory));
    VK(vkBindBufferMemory(device, buffer, memory, 0));
    void *mapped;
    VK(vkMapMemory(device, memory, 0, bytes, 0, &mapped));
    memcpy(mapped, rows, (size_t)bytes);

    const VkDescriptorSetLayoutBinding binding = {
        .binding = 0, .descriptorType = VK_DESCRIPTOR_TYPE_STORAGE_BUFFER,
        .descriptorCount = 1, .stageFlags = VK_SHADER_STAGE_COMPUTE_BIT,
    };
    const VkDescriptorSetLayoutCreateInfo layout_info = {
        .sType = VK_STRUCTURE_TYPE_DESCRIPTOR_SET_LAYOUT_CREATE_INFO, .bindingCount = 1, .pBindings = &binding,
    };
    VkDescriptorSetLayout layout;
    VK(vkCreateDescriptorSetLayout(device, &layout_info, NULL, &layout));
    const VkDescriptorPoolSize pool_size = {VK_DESCRIPTOR_TYPE_STORAGE_BUFFER, 1};
    const VkDescriptorPoolCreateInfo descriptor_info = {
        .sType = VK_STRUCTURE_TYPE_DESCRIPTOR_POOL_CREATE_INFO, .maxSets = 1,
        .poolSizeCount = 1, .pPoolSizes = &pool_size,
    };
    VkDescriptorPool descriptors;
    VK(vkCreateDescriptorPool(device, &descriptor_info, NULL, &descriptors));
    const VkDescriptorSetAllocateInfo set_info = {
        .sType = VK_STRUCTURE_TYPE_DESCRIPTOR_SET_ALLOCATE_INFO,
        .descriptorPool = descriptors, .descriptorSetCount = 1, .pSetLayouts = &layout,
    };
    VkDescriptorSet set;
    VK(vkAllocateDescriptorSets(device, &set_info, &set));
    const VkDescriptorBufferInfo bound_buffer = {.buffer = buffer, .offset = 0, .range = bytes};
    const VkWriteDescriptorSet write = {
        .sType = VK_STRUCTURE_TYPE_WRITE_DESCRIPTOR_SET, .dstSet = set, .dstBinding = 0,
        .descriptorCount = 1, .descriptorType = VK_DESCRIPTOR_TYPE_STORAGE_BUFFER, .pBufferInfo = &bound_buffer,
    };
    vkUpdateDescriptorSets(device, 1, &write, 0, NULL);
    const VkPipelineLayoutCreateInfo pipeline_layout_info = {
        .sType = VK_STRUCTURE_TYPE_PIPELINE_LAYOUT_CREATE_INFO, .setLayoutCount = 1, .pSetLayouts = &layout,
    };
    VkPipelineLayout pipeline_layout;
    VK(vkCreatePipelineLayout(device, &pipeline_layout_info, NULL, &pipeline_layout));
    VkShaderModule shader = load_module(device, argv[1]);
    const VkComputePipelineCreateInfo pipeline_info = {
        .sType = VK_STRUCTURE_TYPE_COMPUTE_PIPELINE_CREATE_INFO,
        .stage = {
            .sType = VK_STRUCTURE_TYPE_PIPELINE_SHADER_STAGE_CREATE_INFO,
            .stage = VK_SHADER_STAGE_COMPUTE_BIT, .module = shader, .pName = "main",
        },
        .layout = pipeline_layout,
    };
    VkPipeline pipeline;
    VK(vkCreateComputePipelines(device, VK_NULL_HANDLE, 1, &pipeline_info, NULL, &pipeline));

    const VkCommandPoolCreateInfo cmd_pool_info = {
        .sType = VK_STRUCTURE_TYPE_COMMAND_POOL_CREATE_INFO, .queueFamilyIndex = family,
    };
    VkCommandPool cmd_pool;
    VK(vkCreateCommandPool(device, &cmd_pool_info, NULL, &cmd_pool));
    const VkCommandBufferAllocateInfo command_info = {
        .sType = VK_STRUCTURE_TYPE_COMMAND_BUFFER_ALLOCATE_INFO, .commandPool = cmd_pool,
        .level = VK_COMMAND_BUFFER_LEVEL_PRIMARY, .commandBufferCount = 1,
    };
    VkCommandBuffer command;
    VK(vkAllocateCommandBuffers(device, &command_info, &command));
    const VkCommandBufferBeginInfo command_begin = {
        .sType = VK_STRUCTURE_TYPE_COMMAND_BUFFER_BEGIN_INFO, .flags = VK_COMMAND_BUFFER_USAGE_ONE_TIME_SUBMIT_BIT,
    };
    VK(vkBeginCommandBuffer(command, &command_begin));
    vkCmdBindPipeline(command, VK_PIPELINE_BIND_POINT_COMPUTE, pipeline);
    vkCmdBindDescriptorSets(command, VK_PIPELINE_BIND_POINT_COMPUTE, pipeline_layout, 0, 1, &set, 0, NULL);
    vkCmdDispatch(command, count, 1, 1);
    const VkMemoryBarrier barrier = {
        .sType = VK_STRUCTURE_TYPE_MEMORY_BARRIER, .srcAccessMask = VK_ACCESS_SHADER_WRITE_BIT,
        .dstAccessMask = VK_ACCESS_HOST_READ_BIT,
    };
    vkCmdPipelineBarrier(command, VK_PIPELINE_STAGE_COMPUTE_SHADER_BIT, VK_PIPELINE_STAGE_HOST_BIT,
                         0, 1, &barrier, 0, NULL, 0, NULL);
    VK(vkEndCommandBuffer(command));

    const VkSubmitInfo submit = {
        .sType = VK_STRUCTURE_TYPE_SUBMIT_INFO, .commandBufferCount = 1, .pCommandBuffers = &command,
    };
    VK(vkQueueSubmit(queue, 1, &submit, VK_NULL_HANDLE));
    VK(vkQueueWaitIdle(queue));
    memcpy(rows, mapped, (size_t)bytes);
    puts("a\tb\tc\tglsl_fma\tfma_khr\tseparate");
    for (unsigned i = 0; i < count; ++i) {
        for (unsigned j = 0; j < 6; ++j) {
            printf("%08" PRIx32 "%c", rows[i][j], j < 5 ? '\t' : '\n');
        }
    }

    vkDestroyCommandPool(device, cmd_pool, NULL);
    vkDestroyPipeline(device, pipeline, NULL);
    vkDestroyShaderModule(device, shader, NULL);
    vkDestroyPipelineLayout(device, pipeline_layout, NULL);
    vkDestroyDescriptorPool(device, descriptors, NULL);
    vkDestroyDescriptorSetLayout(device, layout, NULL);
    vkUnmapMemory(device, memory);
    vkDestroyBuffer(device, buffer, NULL);
    vkFreeMemory(device, memory, NULL);
    vkDestroyDevice(device, NULL);
    vkDestroyInstance(instance, NULL);
}
