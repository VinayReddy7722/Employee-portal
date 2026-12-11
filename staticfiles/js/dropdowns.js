// Initialize Select2 for all dropdowns
$(document).ready(function () {
    // Initialize all select2 dropdowns
    $('.select2').select2({
        theme: 'bootstrap4',
        width: '100%',
        allowClear: true
    });

    // Handle company-project dependency
    $('#id_company').on('change', function () {
        var companyId = $(this).val();
        var projectSelect = $('#id_project');

        // Clear current options
        projectSelect.empty();
        projectSelect.append($('<option></option>').val('').text('Select Project'));

        if (companyId) {
            // Fetch projects for selected company
            $.ajax({
                url: '/api/projects/',
                data: {
                    'company': companyId
                },
                dataType: 'json',
                success: function (data) {
                    $.each(data, function (index, item) {
                        projectSelect.append(
                            $('<option></option>').val(item.id).text(item.project_name)
                        );
                    });
                    // Trigger change to update Select2
                    projectSelect.trigger('change');
                }
            });
        }
    });

    // Handle dynamic filtering
    $('.dynamic-filter').on('change', function () {
        var filterValue = $(this).val();
        var targetSelect = $($(this).data('target'));

        if (filterValue) {
            $.ajax({
                url: $(this).data('url'),
                data: {
                    'filter': filterValue
                },
                dataType: 'json',
                success: function (data) {
                    targetSelect.empty();
                    targetSelect.append($('<option></option>').val('').text('Select Option'));
                    $.each(data, function (index, item) {
                        targetSelect.append(
                            $('<option></option>').val(item.id).text(item.name)
                        );
                    });
                    targetSelect.trigger('change');
                }
            });
        }
    });

    // Handle search functionality
    $('.select2').on('select2:open', function () {
        setTimeout(function () {
            $('.select2-search__field').attr('placeholder', 'Search...');
        }, 10);
    });

    // Handle clear button
    $('.select2').on('select2:clear', function () {
        $(this).val('').trigger('change');
    });
}); 